import boto3
import os
import logging
import re
import hashlib
import json
import time
from botocore.exceptions import ClientError, BotoCoreError
from functools import wraps

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)
logging.basicConfig(
    format='%(asctime)s - %(levelname)s - %(message)s - [%(funcName)s]',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Environment variables
SOURCE_REGION = os.environ['SOURCE_REGION']
DR_REGION = os.environ['DR_REGION']
MAX_RETRIES = int(os.environ.get('MAX_RETRIES', 5))
BASE_WAIT_TIME = int(os.environ.get('BASE_WAIT_TIME', 2))
ASSOCIATION_RETRIES = int(os.environ.get('ASSOCIATION_RETRIES', 3))

# Initialize clients
wafv2_source = boto3.client('wafv2', region_name=SOURCE_REGION)
wafv2_dr = boto3.client('wafv2', region_name=DR_REGION)
elbv2_dr = boto3.client('elbv2', region_name=DR_REGION)
sts_client = boto3.client('sts')

def association_retry(max_retries=ASSOCIATION_RETRIES, base_wait=BASE_WAIT_TIME):
    """Custom retry decorator for association operations"""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except ClientError as e:
                    error_code = e.response['Error']['Code']
                    if attempt == max_retries - 1:
                        raise
                    
                    if error_code in ['WAFUnavailableEntityException', 'ThrottlingException']:
                        wait_time = base_wait * (2 ** attempt)
                        logger.warning(f"Retrying {func.__name__} in {wait_time}s (attempt {attempt+1}/{max_retries})")
                        time.sleep(wait_time)
                        continue
                    raise
            return func(*args, **kwargs)
        return wrapper
    return decorator

def sanitize_alb_name(name):
    """Generate DR ALB name matching ALB migration naming convention"""
    clean_name = re.sub(r'[^A-Za-z0-9-]', '', name)
    return clean_name[:32]

@association_retry()
def get_web_acls():
    """Retrieve regional Web ACLs with manual pagination"""
    web_acls = []
    response = wafv2_source.list_web_acls(Scope='REGIONAL')
    web_acls.extend(response.get('WebACLs', []))

    while 'NextMarker' in response:
        response = wafv2_source.list_web_acls(
            Scope='REGIONAL',
            NextMarker=response['NextMarker']
        )
        web_acls.extend(response.get('WebACLs', []))

    return web_acls

@association_retry()
def get_web_acl_details(name, id):
    """Get Web ACL configuration details"""
    return wafv2_source.get_web_acl(
        Name=name,
        Scope='REGIONAL',
        Id=id
    )['WebACL']

def create_dr_web_acl(web_acl):
    """Replicate Web ACL in DR region with validation fixes"""
    web_acl_copy = json.loads(json.dumps(web_acl))

    # Clean up rules configuration
    for rule in web_acl_copy.get('Rules', []):
        for field in ['RuleLabels', 'CaptchaConfig', 'ChallengeConfig']:
            rule.pop(field, None)

        statement = rule.get('Statement', {})
        if 'ManagedRuleGroupStatement' in statement:
            mgmt_stmt = statement['ManagedRuleGroupStatement']
            if 'VendorARN' in mgmt_stmt:
                mgmt_stmt['VendorARN'] = mgmt_stmt['VendorARN'].replace(
                    f':{SOURCE_REGION}:',
                    f':{DR_REGION}:'
                )

    params = {
        'Name': web_acl_copy['Name'],
        'Scope': 'REGIONAL',
        'DefaultAction': web_acl_copy['DefaultAction'],
        'Rules': web_acl_copy['Rules'],
        'VisibilityConfig': web_acl_copy['VisibilityConfig']
    }

    # Add optional parameters with validation
    optional_fields = {
        'Description': web_acl_copy.get('Description'),
        'Tags': web_acl_copy.get('Tags'),
        'CustomResponseBodies': web_acl_copy.get('CustomResponseBodies'),
        'CaptchaConfig': web_acl_copy.get('CaptchaConfig'),
        'ChallengeConfig': web_acl_copy.get('ChallengeConfig'),
        'TokenDomains': web_acl_copy.get('TokenDomains'),
        'AssociationConfig': web_acl_copy.get('AssociationConfig')
    }

    for key, value in optional_fields.items():
        if value:
            params[key] = value

    try:
        return wafv2_dr.create_web_acl(**params)
    except ClientError as e:
        if e.response['Error']['Code'] == 'WAFDuplicateItemException':
            account_id = sts_client.get_caller_identity()['Account']
            return {
                'Summary': {
                    'ARN': f"arn:aws:wafv2:{DR_REGION}:{account_id}:regional/webacl/{web_acl_copy['Name']}/{web_acl_copy['Id']}"
                }
            }
        raise

@association_retry()
def get_associated_resources(web_acl_arn):
    """Get associated ALBs with manual pagination"""
    resources = []
    response = wafv2_source.list_resources_for_web_acl(
        WebACLArn=web_acl_arn,
        ResourceType='APPLICATION_LOAD_BALANCER'
    )
    resources.extend(response.get('ResourceArns', []))

    while 'NextMarker' in response:
        response = wafv2_source.list_resources_for_web_acl(
            WebACLArn=web_acl_arn,
            ResourceType='APPLICATION_LOAD_BALANCER',
            NextMarker=response['NextMarker']
        )
        resources.extend(response.get('ResourceArns', []))

    return resources

def get_dr_alb_arn(source_arn):
    """Map source ALB ARN to DR ALB ARN using load balancer name (assumed same in both regions)"""
    try:
        match = re.search(r'loadbalancer/(app|net)/([^/]+)/', source_arn)
        if not match:
            raise ValueError(f"Could not extract name from ARN: {source_arn}")

        alb_name = match.group(2)

        # Fetch all load balancers in DR region
        paginator = elbv2_dr.get_paginator('describe_load_balancers')
        for page in paginator.paginate():
            for lb in page['LoadBalancers']:
                if lb['LoadBalancerName'] == alb_name:
                    return lb['LoadBalancerArn']

        logger.error(f"DR ALB with name '{alb_name}' not found")
        return None
    except Exception as e:
        logger.error(f"Could not find DR ALB for {source_arn}: {e}")
        return None

def validate_alb_state(alb_arn):
    """Check if ALB is in active state"""
    try:
        response = elbv2_dr.describe_load_balancers(
            LoadBalancerArns=[alb_arn]
        )
        return response['LoadBalancers'][0]['State']['Code'] == 'active'
    except ClientError:
        return False

@association_retry(max_retries=5, base_wait=3)
def associate_waf_with_alb(web_acl_arn, alb_arn):
    """Associate WAF with ALB with enhanced retry logic"""
    if not validate_alb_state(alb_arn):
        raise ValueError(f"ALB {alb_arn} not in active state")

    wafv2_dr.associate_web_acl(
        WebACLArn=web_acl_arn,
        ResourceArn=alb_arn
    )

def lambda_handler(event, context):
    success_count = 0
    failure_count = 0

    try:
        web_acls = get_web_acls()
        logger.info(f"Processing {len(web_acls)} Web ACLs")

        for web_acl_summary in web_acls:
            try:
                web_acl = get_web_acl_details(
                    web_acl_summary['Name'],
                    web_acl_summary['Id']
                )

                # Create/reuse Web ACL
                try:
                    dr_web_acl = create_dr_web_acl(web_acl)
                    dr_web_acl_arn = dr_web_acl['Summary']['ARN']
                    logger.info(f"Created Web ACL: {dr_web_acl_arn}")
                    success_count += 1

                    # Allow propagation time
                    time.sleep(15)

                except Exception as e:
                    logger.error(f"Web ACL creation failed: {str(e)}")
                    failure_count += 1
                    continue

                # Process associations
                associated_arns = get_associated_resources(web_acl['ARN'])
                logger.info(f"Found {len(associated_arns)} associations")

                for source_arn in associated_arns:
                    try:
                        dr_alb_arn = get_dr_alb_arn(source_arn)
                        if not dr_alb_arn:
                            logger.error("DR ALB not found")
                            failure_count += 1
                            continue

                        associate_waf_with_alb(dr_web_acl_arn, dr_alb_arn)
                        logger.info(f"Associated {dr_alb_arn}")
                        success_count += 1
                    except Exception as e:
                        logger.error(f"Association failed: {str(e)}")
                        failure_count += 1

            except Exception as e:
                logger.error(f"Web ACL processing failed: {str(e)}")
                failure_count += 1

        return {
            'statusCode': 200 if success_count > 0 else 500,
            'body': json.dumps({
                'message': 'WAF migration completed',
                'successes': success_count,
                'failures': failure_count
            })
        }

    except Exception as e:
        logger.error(f"Fatal error: {str(e)}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }

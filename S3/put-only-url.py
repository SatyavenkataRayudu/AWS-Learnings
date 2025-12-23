import boto3
from botocore.exceptions import NoCredentialsError
import mimetypes

# Initialize S3 client
s3 = boto3.client('s3')

# File and bucket info
bucket_name = 'ddewfwef'
object_name = 'Install Nginx.docx'  # assuming it's a Word doc
content_type = mimetypes.guess_type(object_name)[0] or 'application/octet-stream'

try:
    # Generate pre-signed URL for PUT (upload)
    presigned_url = s3.generate_presigned_url(
        'put_object',
        Params={
            'Bucket': bucket_name,
            'Key': object_name,
            'ContentType': content_type
        },
        ExpiresIn=3600  # URL valid for 1 hour
    )

    print("Upload URL:")
    print(presigned_url)

except NoCredentialsError:
    print("AWS credentials not found.")

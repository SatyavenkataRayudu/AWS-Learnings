														CloudwatchAgent
===============================================================================================================================
https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/install-CloudWatch-Agent-on-first-instance.html

Create An IAM ROLE:
Policies: CloudWatchAgentServerPolicy, AmazonEC2RoleforSSM, CloudWatchAgentAdminPolicy.
link to read more:https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/create-iam-roles-for-cloudwatch-agent.html
--------------------------------------------------------------------------------------------------------------------------------------
link to read more:https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Agent-Configuration-File-Details.html
https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/create-cloudwatch-agent-configuration-file-wizard.html
	
Now upload the CloudWatchAgent configuration file to system manager parameter store:


Open aws System Manager console- go to parameter store:
choose Create Parameter
Name must be AmazonCloudWatch-Linux (due to IAM Role:"Resource": "arn:aws:ssm:*:*:parameter/AmazonCloudWatch-*")
Type: String
value: 
	{
      "agent": {
        "metrics_collection_interval": 300,
        "logfile": "/opt/aws/amazon-cloudwatch-agent/logs/amazon-cloudwatch-agent.log"
      },
      "metrics": {
        "metrics_collected": {
          "disk": {
            "resources": [
              "*"
            ],
            "measurement": [
              "disk_used_percent",
              "diskio_reads",
              "diskio_writes"
            ],
             "ignore_file_system_types": [
              "sysfs", "devtmpfs","tmpfs"
            ],
            "metrics_collection_interval": 300
          },
          "mem": {
            "measurement": [
              "mem_used_percent"
            ],
            "metrics_collection_interval": 300
          }
        },
        "append_dimensions": {
          "ImageId": "${aws:ImageId}",
          "InstanceId": "${aws:InstanceId}",
          "InstanceType": "${aws:InstanceType}",
          "AutoScalingGroupName": "${aws:AutoScalingGroupName}"
        },
        "aggregation_dimensions" : [["ImageId"], ["InstanceId", "InstanceType"], ["d1"],[]]
      }
	}
-----------------------------------------------------------------------------------------------------------------------------------------------------
Choose create parameter
For Windows:
{
    "metrics": {
        "append_dimensions": {
            "AutoScalingGroupName": "${aws:AutoScalingGroupName}",
            "ImageId": "${aws:ImageId}",
            "InstanceId": "${aws:InstanceId}"
        },
        "aggregation_dimensions": [
            ["AutoScalingGroupName"]
        ],
        "metrics_collected": {
            "LogicalDisk": {
                "measurement": [
                    "disk_used_percent",
                    "% Free Space",
                    "diskio_reads",
                    "diskio_writes"
                ],
                "metrics_collection_interval": 300,
                "resources": [
                    "*"
                ]
            },
            "Memory": {
                "measurement": [
                    "% Committed Bytes In Use",
                    "mem_used_percent"
                ],
                "metrics_collection_interval": 300
            },
            "statsd": {
                "metrics_aggregation_interval": 300,
                "metrics_collection_interval": 300,
                "service_address": ":8125"
            }
        }
    }
}
---------------------------------------------------------------------------------------------------------
Now update the OS(either manually or by system manager)
----------------------------------------------------------------------------------------------------------
Update SSM agent on instance
System Manager:
Run Command: AWS-UpdateSSMAgent
Targets: instance
check platform within  AWS Command Line Interface command tab and run at last.
---------------------------------------------------------------------------------------------------------
Install Cloudwatch agent on instance.
Run Command: 

In the Command document list, choose AWS-ConfigureAWSPackage

In the Targets area, choose the instance on which to install the CloudWatch agent.

In the Action list, choose Install.

In the Name field, type AmazonCloudWatchAgent

Leave Version set to latest to install the latest version of the agent.

check platform within  AWS Command Line Interface command tab and Choose Run at last.
-------------------------------------------------------------------------------------------------------------------	
Choose Run command.

In the Command document list, choose AmazonCloudWatch-ManageAgent

In the Targets area, choose the instances where you installed the CloudWatch agent.

In the Action list, choose configure.

In the Optional Configuration Source list, choose ssm.

In the Optional Configuration Location box, type the name of the agent configuration file that you created and saved to Systems Manager Parameter Store, example- Optional Configuration Location: AmazonCloudWatch-Linux.

In the Optional Restart list, choose yes to start the agent.
-----------------------------------------------------------------------------------------------------------------------------
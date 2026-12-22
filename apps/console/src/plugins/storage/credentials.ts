import type { BucketMade } from "@/contract/projects"

/** What an app needs to reach a new bucket over S3, as one text to copy. */
export function credentialsOf({ bucket, accessKeyId, secretAccessKey }: BucketMade): string {
  return [
    `Endpoint: ${bucket.endpoint}`,
    `Bucket: ${bucket.name}`,
    ...(secretAccessKey
      ? [`Access key ID: ${accessKeyId}`, `Secret access key: ${secretAccessKey}`]
      : ["No access key was made. Ask the platform's admin for one."]),
  ].join("\n")
}

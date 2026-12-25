# Orbit API Developer Guide

## Authentication

All API requests must include an API key in the Authorization header using the Bearer scheme. API keys can be created and rotated from the developer console. Keys expire after 90 days.

## Rate Limits

The standard plan allows 600 requests per minute per API key. The enterprise plan allows 6000 requests per minute. Exceeding the limit returns HTTP status 429 with a Retry-After header.

## Webhooks

Webhooks deliver event notifications via HTTPS POST. Each delivery is signed with an HMAC-SHA256 signature in the X-Orbit-Signature header. Failed deliveries are retried with exponential backoff for up to 24 hours.

## Pagination

List endpoints use cursor-based pagination. Pass the next_cursor value from a response as the cursor query parameter to fetch the next page. The maximum page size is 100 items.

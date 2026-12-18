import httpx

from nimbusdesk.client import base_url

response = httpx.get(base_url + "/health", timeout=35)
print(response.raise_for_status().json())

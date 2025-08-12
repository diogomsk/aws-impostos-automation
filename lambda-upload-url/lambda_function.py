import os, json, boto3, re, base64
from botocore.exceptions import ClientError

s3 = boto3.client("s3")
BUCKET = os.environ.get("BUCKET_NAME", "envio-impostos-atual")

ALLOWED = set()  # opcional: {"DTMF","Teste"}
CLIENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,50}$")

CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",          # troque pelo seu domínio depois
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "POST,OPTIONS",
}

def respond(status, body):
    return {"statusCode": status, "headers": CORS_HEADERS, "body": json.dumps(body)}

def get_method(event):
    return event.get("httpMethod") or event.get("requestContext", {}).get("http", {}).get("method")

def get_body(event):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    return body

def lambda_handler(event, context):
    method = get_method(event)
    if method == "OPTIONS":
        return respond(200, {"ok": True})

    try:
        data = json.loads(get_body(event) or "{}")
        cliente = (data.get("cliente") or "").strip()
        filename = (data.get("filename") or "").strip()

        if not CLIENT_RE.match(cliente):
            return respond(400, {"error":"cliente inválido"})
        if ALLOWED and cliente not in ALLOWED:
            return respond(403, {"error":"cliente não autorizado"})
        if not filename.lower().endswith(".pdf"):
            return respond(400, {"error":"apenas .pdf permitido"})

        key = f"{cliente}/{filename}"
        conditions = [
            {"bucket": BUCKET},
            ["starts-with", "$key", f"{cliente}/"],
            ["content-length-range", 1, 10 * 1024 * 1024],
            ["starts-with", "$Content-Type", "application/pdf"]
        ]
        fields = {"Content-Type": "application/pdf"}

        presigned = s3.generate_presigned_post(
            Bucket=BUCKET,
            Key=key,
            Fields=fields,
            Conditions=conditions,
            ExpiresIn=300
        )

        return respond(200, {
            "uploadUrl": presigned["url"],
            "fields": presigned["fields"],
            "key": key,
            "expiresIn": 300
        })

    except ClientError as e:
        return respond(500, {"error": e.response.get('Error', {})})
    except Exception as e:
        return respond(500, {"error": f"unexpected: {str(e)}"})

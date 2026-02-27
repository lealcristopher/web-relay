import os
import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel
from typing import Optional, Dict
import time
import json

app = FastAPI(title="HTTP Relay Node")

class RelayInstruction(BaseModel):
    url: str
    method: str = "GET"
    headers: Optional[Dict[str, str]] = None
    params: Optional[Dict[str, str]] = None 
    body: Optional[str] = None
    timeout: Optional[float] = 30.0

@app.post("/relay")
async def execute_relay(instruction: RelayInstruction):
    """
    Recebe uma instrução HTTP, executa contra o alvo e retorna o diagnóstico.
    """
    async with httpx.AsyncClient(follow_redirects=True) as client:
        try:
            # Executa a requisição ao alvo (target)
            resp = await client.request(
                method=instruction.method,
                url=instruction.url,
                headers=instruction.headers,
                params=instruction.params,  
                content=instruction.body,
                timeout=instruction.timeout
            )
            
            return {
                "node_info": {
                    "name": os.getenv("NODE_NAME", "unnamed-node"),
                    "region": os.getenv("KOYEB_REGION", "unknown")
                },
                "target_response": {
                    "status_code": resp.status_code,
                    "headers": dict(resp.headers),
                    "body": resp.text
                }
            }
        except Exception as e:
            return {
                "error": str(type(e).__name__),
                "message": str(e),
                "node": os.getenv("NODE_NAME", "unnamed-node")
            }

@app.get("/health")
async def health():
    return {"status": "ready", "node": os.getenv("NODE_NAME", "unnamed-node")}


async def persist_to_loki(instruction, target_response, latency):
    loki_url = os.getenv("LOKI_URL") 
    loki_user = os.getenv("LOKI_USER")
    loki_token = os.getenv("LOKI_TOKEN")

    payload = {
        "streams": [
            {
                "stream": {
                    "job": "web-relay-diagnostics",
                    "node": os.getenv("NODE_NAME", "unnamed"),
                    "method": instruction.method,
                    "status": str(target_response["status_code"])
                },
                "values": [
                    [
                        str(time.time_ns()), 
                        json.dumps({
                            "url": instruction.url,
                            "req_headers": instruction.headers,
                            "req_body": instruction.body,
                            "res_headers": target_response["headers"],
                            "res_body": target_response["body"],
                            "latency_ms": latency
                        })
                    ]
                ]
            }
        ]
    }

    async with httpx.AsyncClient() as client:
        await client.post(loki_url, json=payload, auth=(loki_user, loki_token))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
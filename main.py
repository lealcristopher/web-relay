import os
import json
import time
import httpx
import uvicorn
from fastapi import FastAPI, BackgroundTasks 
from pydantic import BaseModel
from typing import Optional, Dict

app = FastAPI(title="HTTP Relay Node")

class RelayInstruction(BaseModel):
    url: str
    method: str = "GET"
    headers: Optional[Dict[str, str]] = None
    params: Optional[Dict[str, str]] = None 
    body: Optional[str] = None
    timeout: Optional[float] = 30.0
    # Adicionados apenas os IDs solicitados
    session_id: str
    req_id: str


@app.post("/relay")
async def execute_relay(instruction: RelayInstruction, background_tasks: BackgroundTasks):
    start_time = time.perf_counter() 
    
    async with httpx.AsyncClient(follow_redirects=True) as client:
        try:
            resp = await client.request(
                method=instruction.method,
                url=instruction.url,
                headers=instruction.headers,
                params=instruction.params,
                content=instruction.body,
                timeout=instruction.timeout
            )
            
            latency = (time.perf_counter() - start_time) * 1000 
            
            target_response = {
                "status_code": resp.status_code,
                "headers": dict(resp.headers),
                "body": resp.text
            }

            background_tasks.add_task(
                persist_to_loki, 
                instruction, 
                target_response, 
                latency
            )
            
            return {
                "node_info": {"name": os.getenv("NODE_NAME", "unnamed")},
                "target_response": target_response,
                "latency_ms": latency
            }

        except Exception as e:
            return {"error": str(e)}
        
async def persist_to_loki(instruction, target_response, latency):
    loki_url = os.getenv("LOKI_URL") 
    loki_user = os.getenv("LOKI_USER")
    loki_token = os.getenv("LOKI_TOKEN")

    payload = {
        "streams": [
            {
                "stream": {
                    "job": "web-relay-audit",
                    "node": os.getenv("NODE_NAME", "default"),
                    "method": instruction.method,
                    "status": str(target_response["status_code"]), # Já está aqui como LABEL
                    "target_host": instruction.url.split('/')[2] if "://" in instruction.url else "unknown",
                    "session_id": instruction.session_id,
                    "req_id": instruction.req_id
                },
                "values": [
                    [
                        str(time.time_ns()), 
                        json.dumps({
                            "session_id": instruction.session_id,
                            "req_id": instruction.req_id,
                            "status_code": target_response["status_code"], # ADICIONADO AQUI
                            "url_base": instruction.url.split('?')[0],
                            "params": instruction.params,
                            "req_headers": instruction.headers,
                            "req_body": instruction.body,
                            "res_headers": target_response["headers"],
                            "res_body": target_response["body"],
                            "latency_ms": round(latency, 2)
                        })
                    ]
                ]
            }
        ]
    }
    
    async with httpx.AsyncClient() as client:
        await client.post(loki_url, json=payload, auth=(loki_user, loki_token))        

@app.get("/health")
async def health():
    return {"status": "ready", "node": os.getenv("NODE_NAME", "unnamed-node")}

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
"""Opt-in ASGI entrypoint. Existing WSGI deployment remains unchanged."""
import os
from a2wsgi import WSGIMiddleware
from wsgi import app as http_app, connect_database
from mobster.realtime_gateway import Gateway

http=WSGIMiddleware(http_app,workers=4,send_queue_size=8)
gateway=Gateway(connect_database,os.getenv("MOBSTER_REALTIME_LISTEN_DSN","").strip(),
    origins=tuple(origin.strip() for origin in
        os.getenv("MOBSTER_REALTIME_ALLOWED_ORIGINS","").split(",") if origin.strip()))

async def app(scope,receive,send):
    kind=scope["type"]
    if kind=="lifespan":
        while True:
            message=await receive()
            if message["type"]=="lifespan.startup":
                try:
                    await gateway.start()
                except Exception:
                    await send({"type":"lifespan.startup.failed","message":"Realtime runtime initialization failed"})
                    return
                await send({"type":"lifespan.startup.complete"})
            elif message["type"]=="lifespan.shutdown":
                await gateway.stop()
                await send({"type":"lifespan.shutdown.complete"})
                return
    elif kind=="websocket":
        await gateway.socket(scope,receive,send)
    elif kind=="http":
        await http(scope,receive,send)

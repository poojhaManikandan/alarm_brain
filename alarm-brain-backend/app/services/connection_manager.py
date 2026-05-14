from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self._active_connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._active_connections.discard(websocket)

    async def broadcast(self, message: dict) -> None:
        stale_connections: list[WebSocket] = []

        for connection in self._active_connections:
            try:
                await connection.send_json(message)
            except RuntimeError:
                stale_connections.append(connection)

        for connection in stale_connections:
            self.disconnect(connection)


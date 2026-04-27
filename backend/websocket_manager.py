from typing import Dict, List, Set, Tuple

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[int, List[Tuple[WebSocket, int]]] = {}

    async def connect(self, workspace_id: int, websocket: WebSocket, user_id: int):
        await websocket.accept()
        self.active_connections.setdefault(workspace_id, []).append((websocket, user_id))

    def disconnect(self, workspace_id: int, websocket: WebSocket):
        connections = self.active_connections.get(workspace_id)
        if not connections:
            return
        remaining = [(sock, uid) for sock, uid in connections if sock is not websocket]
        if remaining:
            self.active_connections[workspace_id] = remaining
        else:
            self.active_connections.pop(workspace_id, None)

    async def broadcast(self, workspace_id: int, message: dict):
        for sock, _uid in list(self.active_connections.get(workspace_id, [])):
            try:
                await sock.send_json(message)
            except Exception:
                try:
                    await sock.close()
                except Exception:
                    pass
                self.disconnect(workspace_id, sock)

    def online_user_ids(self, workspace_id: int) -> Set[int]:
        return {uid for _sock, uid in self.active_connections.get(workspace_id, [])}

from utils.convex import current_school_id


class ConnectionManager:
    def __init__(self):
        self.active_connections = {}

    async def connect(self, websocket, context):
        await websocket.accept()
        self.active_connections[websocket] = context

    def disconnect(self, websocket):
        self.active_connections.pop(websocket, None)

    async def broadcast(self, data: dict):
        school = current_school_id.get()
        if not school:
            return
        for connection, context in list(self.active_connections.items()):
            if str(context.school_id) != str(school):
                continue
            if data.get("channel") == "finance" and context.role not in {
                "school_admin", "principal", "vice_principal", "bursar", "accountant", "cashier", "super_admin"
            }:
                continue
            # Send only invalidation signals. Refreshes go through current
            # membership checks, even for sockets opened before suspension.
            try:
                await connection.send_json({"event": data.get("event"), "channel": data.get("channel")})
            except (RuntimeError, OSError):
                self.disconnect(connection)


socket_manager = ConnectionManager()

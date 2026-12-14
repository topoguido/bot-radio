import time
import socket
import mylib
from umqtt.simple import MQTTClient

class MqttManager:

    def __init__(self, client_id, server, port,
                 topic_cmd, topic_status, topic_resp):

        self.client_id = client_id
        self.server = server
        self.port = port

        self.topic_cmd = topic_cmd
        self.topic_status = topic_status
        self.topic_resp = topic_resp

        self.client = MQTTClient(
            client_id=self.client_id,
            server=self.server,
            port=self.port
        )

        self.response_received = False
        self.response_payload = None
        self.pc_online = False
        self.connected = False
        self.last_status = None


        self.client.set_callback(self._on_message)
        
        self.pc_online = False

    # -------------------------------------------------

    def _on_message(self, topic, msg):
        payload = msg.decode().strip()
        mylib.log_print("MQTT recibido:", topic, payload, level=mylib.DEBUG)

        if topic == self.topic_status:
            self.last_status = payload
            if payload == "pc online":
                self.pc_online = True
            elif payload == "offline":
                self.pc_online = False

        elif topic == self.topic_resp:
            self.response_payload = payload
            self.response_received = True
            if payload == "apagando":
                self.pc_online = False


    # -------------------------------------------------

    def broker_available(self, timeout_s=1):
        sock = None

        try:
            address = socket.getaddrinfo(
                self.server,
                self.port
            )[0][-1]

            sock = socket.socket()
            sock.settimeout(timeout_s)
            sock.connect(address)
            return True

        except OSError:
            return False

        finally:
            if sock is not None:
                sock.close()

    # -------------------------------------------------

    def connect(self):
        self.connected = False
        self.pc_online = False

        if not self.broker_available(timeout_s=1):
            mylib.log_print("Broker MQTT no disponible", level=mylib.WARNING)
            return False

        try:
            self.client.connect()
            self.client.subscribe(self.topic_resp, qos=1)
            self.client.subscribe(self.topic_status)
            self.connected = True
            self.flush(duration_ms=500)
            mylib.log_print("MQTT conectado")
            return True
        except Exception as e:
            self.connected = False
            self.pc_online = False
            mylib.log_print(
                "Error conectando MQTT:",
                repr(e),
                level=mylib.ERROR,
                exception=e,
            )

            return False

    # -------------------------------------------------

    def flush(self, duration_ms=300):
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < duration_ms:
            self.client.check_msg()
            time.sleep_ms(20)

    # -------------------------------------------------
    def request(self, payload, expected_response, timeout_ms=5000):
        if not self.connected:
            return None

        try:
            # Descarta mensajes viejos antes de iniciar la peticion.
            self.flush()
            self.response_received = False
            self.response_payload = None
            self.client.publish(
                self.topic_cmd,
                payload,
                retain=False,
                qos=1,
            )

            start = time.ticks_ms()

            while True:
                self.client.check_msg()

                if self.response_received:
                    response = self.response_payload
                    self.response_received = False
                    self.response_payload = None

                    if response == expected_response:
                        return response

                    mylib.log_print(
                        "Respuesta MQTT inesperada:",
                        response,
                        level=mylib.WARNING,
                    )

                if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                    return None
                time.sleep_ms(100)
        except Exception as e:
            self.connected = False
            self.pc_online = False
            mylib.log_print(
                "Error en peticion MQTT:",
                repr(e),
                level=mylib.ERROR,
                exception=e,
            )
            return None


    # -------------------------------------------------

    def loop(self):
        if not self.connected:
            return False

        try:
            self.client.check_msg()
            return True

        except Exception as e:
            self.connected = False
            self.pc_online = False
            mylib.log_print(
                "Error procesando MQTT:",
                repr(e),
                level=mylib.ERROR,
                exception=e,
            )
            return False

"""Cuckoo IoT constants."""

from datetime import timedelta

DOMAIN = "cuckoo_iot"
# Poll this often normally, and back off once MQTT push is connected.
INTERVAL = timedelta(seconds=60)
PUSH_INTERVAL = timedelta(minutes=10)
EXPIRES_AT = "expires_at"
REFRESH_TOKEN = "refresh_token"

# Login returns an AWS Cognito user-pool token that lasts a day, plus a
# longer-lived refresh token. The app's client id is embedded in the access
# token, so the integration can renew the session directly against Cognito
# instead of asking the user to sign in again every day.
COGNITO_URL = "https://cognito-idp.ap-northeast-2.amazonaws.com/"
COGNITO_CLIENT_ID = "4onh7fohedee1ismg4ds8o01o"

# The official app opens one MQTT connection to an Amazon MQ broker and
# subscribes to each cooker's status topic. The broker address and the
# username and password are the same for every account; the app embeds them
# and no observed REST call hands them out. They are reproduced here so the
# integration can receive the same push updates.
MQTT_HOST = "b-42606143-9a8f-4e11-bcde-d0e4793b8648-1.mq.ap-northeast-2.amazonaws.com"
MQTT_PORT = 8883
MQTT_USERNAME = "cuckoo_iot"
MQTT_PASSWORD = "cuck00^iot@$2024"
MQTT_TOPIC = "things.{device}.reported"

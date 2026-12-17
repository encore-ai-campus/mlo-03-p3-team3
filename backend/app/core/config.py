from os import getenv

DATABASE_URL = getenv("DATABASE_URL")
POST_UPDATE_TEST_ENABLED = getenv("POST_UPDATE_TEST_ENABLED") == "1"

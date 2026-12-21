import os

# keep the api's background threads (vision pipeline, sumo loop) off during tests
os.environ["TRAFFICSENSE_WORKERS"] = "0"

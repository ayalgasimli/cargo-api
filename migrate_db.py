import os
from dotenv import load_dotenv
from pymongo import MongoClient

# Load environment variables
load_dotenv()

# Get MongoDB URI
MONGODB_URI = os.environ.get("MONGODB_URI")
MONGODB_DB = os.environ.get("MONGODB_DB", "cargo")
MONGODB_COLLECTION = os.environ.get("MONGODB_COLLECTION", "shipments")

if not MONGODB_URI:
    print("Error: MONGODB_URI environment variable is not set")
    exit(1)

try:
    # Connect to MongoDB
    print(f"Connecting to MongoDB...")
    mongo = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
    shipments = mongo[MONGODB_DB][MONGODB_COLLECTION]
    
    # Test connection
    mongo.server_info()
    print("Connected successfully!")

    # Perform update
    print("Updating all shipments to have a default delivery address...")
    result = shipments.update_many(
        {}, # Match all documents
        { "$set": { "deliveryAddress": "Varsayılan Adres, Istanbul/TR" } }
    )
    
    print(f"Success! Matched {result.matched_count} documents and modified {result.modified_count} documents.")

except Exception as e:
    print(f"An error occurred: {e}")

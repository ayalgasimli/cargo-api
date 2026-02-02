import os
import re
import json
import sys
import logging
import threading
from datetime import datetime
from dotenv import load_dotenv
from pymongo import MongoClient

from elevenlabs import ElevenLabs
from elevenlabs.conversational_ai.conversation import Conversation, ClientTools
from elevenlabs.conversational_ai.default_audio_interface import DefaultAudioInterface

load_dotenv()

# ---------- Logging Setup ----------
LOG_DIR = "logs"
os.makedirs(LOG_DIR, exist_ok=True)

logger = logging.getLogger("cargo_agent")
logger.setLevel(logging.DEBUG)

# Console handler (INFO level)
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_format = logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s', datefmt='%H:%M:%S')
console_handler.setFormatter(console_format)

# File handler (DEBUG level - more detailed)
file_handler = logging.FileHandler(os.path.join(LOG_DIR, "agent.log"), encoding="utf-8")
file_handler.setLevel(logging.DEBUG)
file_format = logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s')
file_handler.setFormatter(file_format)

logger.addHandler(console_handler)
logger.addHandler(file_handler)

# ---------- Conversation Metrics ----------
class ConversationMetrics:
    """Track conversation statistics"""
    def __init__(self):
        self.start_time = datetime.now()
        self.user_messages = 0
        self.agent_messages = 0
        self.tool_calls = {
            "getShipmentByTrackingNumber": 0,
            "latencyStatus": 0,
            "updateDeliveryAddress": 0,
        }
        self.successful_lookups = 0
        self.failed_lookups = 0
        self.escalations = 0
        self.address_updates = 0
    
    def log_user_message(self):
        self.user_messages += 1
    
    def log_agent_message(self, response: str):
        self.agent_messages += 1
        # Detect escalation keywords
        if any(word in response.lower() for word in ["insan desteği", "aktarıyorum", "yönlendiriyorum"]):
            self.escalations += 1
    
    def log_tool_call(self, tool_name: str, success: bool):
        if tool_name in self.tool_calls:
            self.tool_calls[tool_name] += 1
        if success:
            self.successful_lookups += 1
        else:
            self.failed_lookups += 1
        if tool_name == "updateDeliveryAddress" and success:
            self.address_updates += 1
    
    def get_duration_seconds(self) -> float:
        return (datetime.now() - self.start_time).total_seconds()
    
    def get_summary(self) -> dict:
        duration = self.get_duration_seconds()
        return {
            "start_time": self.start_time.isoformat(),
            "duration_seconds": round(duration, 1),
            "user_messages": self.user_messages,
            "agent_messages": self.agent_messages,
            "total_messages": self.user_messages + self.agent_messages,
            "tool_calls": self.tool_calls,
            "successful_lookups": self.successful_lookups,
            "failed_lookups": self.failed_lookups,
            "escalations": self.escalations,
            "address_updates": self.address_updates,
        }
    
    def save_to_db(self, collection):
        """Save metrics to MongoDB"""
        try:
            summary = self.get_summary()
            collection.insert_one(summary)
            logger.info(f"📊 Metrics saved to database")
        except Exception as e:
            logger.error(f"Failed to save metrics: {e}")
    
    def print_summary(self):
        """Print metrics to console"""
        summary = self.get_summary()
        print("\n" + "="*50)
        print("📊 CONVERSATION METRICS")
        print("="*50)
        print(f"Duration: {summary['duration_seconds']}s")
        print(f"Messages: {summary['user_messages']} user, {summary['agent_messages']} agent")
        print(f"Tool calls: {summary['tool_calls']}")
        print(f"Lookups: {summary['successful_lookups']} success, {summary['failed_lookups']} failed")
        print(f"Escalations: {summary['escalations']}")
        print(f"Address updates: {summary['address_updates']}")
        print("="*50)

    def update_global_stats(self, collection):
        """Update global aggregated metrics with averages"""
        try:
            summary = self.get_summary()
            
            # Fetch existing stats to calculate rolling average
            global_stats = collection.find_one({"_id": "global_stats"})
            
            if not global_stats:
                # Initialize if not exists
                new_stats = {
                    "_id": "global_stats",
                    "total_conversations": 1,
                    "avg_duration_seconds": summary["duration_seconds"],
                    "avg_user_messages": summary["user_messages"],
                    "avg_agent_messages": summary["agent_messages"],
                    "avg_successful_lookups": summary["successful_lookups"],
                    "avg_failed_lookups": summary["failed_lookups"],
                    "avg_escalations": summary["escalations"],
                    "avg_address_updates": summary["address_updates"],
                    # Initialize tool usage averages
                    "tool_usage": {k: float(v) for k, v in summary["tool_calls"].items()}
                }
                collection.insert_one(new_stats)
            else:
                # Calculate rolling averages
                n = global_stats.get("total_conversations", 0)
                new_n = n + 1
                
                def update_avg(key_name, new_val):
                    # Helper to calculate new average
                    # Old average key might be "avg_duration_seconds"
                    old_avg = global_stats.get(f"avg_{key_name}", 0)
                    return (old_avg * n + new_val) / new_n

                updates = {
                    "total_conversations": new_n,
                    "avg_duration_seconds": update_avg("duration_seconds", summary["duration_seconds"]),
                    "avg_user_messages": update_avg("user_messages", summary["user_messages"]),
                    "avg_agent_messages": update_avg("agent_messages", summary["agent_messages"]),
                    "avg_successful_lookups": update_avg("successful_lookups", summary["successful_lookups"]),
                    "avg_failed_lookups": update_avg("failed_lookups", summary["failed_lookups"]),
                    "avg_escalations": update_avg("escalations", summary["escalations"]),
                    "avg_address_updates": update_avg("address_updates", summary["address_updates"]),
                }
                
                # Update tool usage averages
                current_tools = global_stats.get("tool_usage", {})
                new_tools = {}
                # Get all known tools from both existing stats and current summary
                all_tools = set(current_tools.keys()) | set(summary["tool_calls"].keys())
                
                for tool in all_tools:
                    old_avg = current_tools.get(tool, 0)
                    val = summary["tool_calls"].get(tool, 0)
                    new_tools[tool] = (old_avg * n + val) / new_n
                
                updates["tool_usage"] = new_tools
                
                collection.update_one(
                    {"_id": "global_stats"},
                    {"$set": updates}
                )

            logger.info(f"🌍 Global metrics updated (Averages)")
        except Exception as e:
            logger.error(f"Failed to update global metrics: {e}")

# Initialize metrics
metrics = ConversationMetrics()

# Global reference for stop control
conversation = None
stop_flag = threading.Event()

def keyboard_listener():
    """Listen for 'q' key to stop the conversation (Windows)"""
    try:
        import msvcrt
        while not stop_flag.is_set():
            if msvcrt.kbhit():
                key = msvcrt.getch().decode('utf-8', errors='ignore').lower()
                if key == 'q':
                    print("\n\n'q' pressed. Ending conversation...")
                    stop_flag.set()
                    if conversation:
                        try:
                            conversation.end_session()
                        except:
                            pass
                    # os._exit(0) - REMOVED to allow finally block to run
    except ImportError:
        # Not on Windows, use input-based fallback
        pass

# ---------- ENV ----------
api_key = os.environ.get("ELEVENLABS_API_KEY")
agent_id = os.environ.get("ELEVENLABS_AGENT_ID")

MONGODB_URI = os.environ.get("MONGODB_URI")
MONGODB_DB = os.environ.get("MONGODB_DB", "cargo")
MONGODB_COLLECTION = os.environ.get("MONGODB_COLLECTION", "shipments")

if not api_key:
    raise ValueError("ELEVENLABS_API_KEY environment variable is not set")
if not agent_id:
    raise ValueError("ELEVENLABS_AGENT_ID environment variable is not set")
if not MONGODB_URI:
    raise ValueError("MONGODB_URI environment variable is not set")

# ---------- Mongo ----------
mongo = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
shipments = mongo[MONGODB_DB][MONGODB_COLLECTION]
metrics_collection = mongo[MONGODB_DB]["conversation_metrics"]
global_metrics_collection = mongo[MONGODB_DB]["global_metrics"]

def _normalize_tracking(tracking: str) -> str:
    tracking = (tracking or "").strip()
    tracking = tracking.replace(" ", "").replace("-", "")
    return tracking

def _is_valid_tracking(tracking: str) -> bool:
    # allow very short test IDs like "123"
    return bool(re.fullmatch(r"[A-Za-z0-9]{1,40}", tracking))


def _to_iso(value):
    # Accept datetime or string; return string ISO where possible
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)

# ---------- Client Tools ----------
def log_message(parameters):
    message = parameters.get("message")
    logger.info(f"Agent message: {message}")
    print(message)

def get_shipment_by_tracking_number(parameters):
    tracking = _normalize_tracking(parameters.get("trackingNumber"))
    logger.info(f"🔍 Tool: getShipmentByTrackingNumber | Tracking: {tracking}")

    if not _is_valid_tracking(tracking):
        result = {"found": False, "errorCode": "INVALID_TRACKING_NUMBER"}
        logger.warning(f"   Result: Invalid tracking number")
        return json.dumps(result)

    doc = shipments.find_one({"trackingNumber": tracking}, {"_id": 0})
    if not doc:
        result = {"found": False, "errorCode": "NOT_FOUND"}
        logger.warning(f"   Result: Not found in database")
        metrics.log_tool_call("getShipmentByTrackingNumber", False)
        return json.dumps(result)

    result = {
        "found": True,
        "trackingNumber": tracking,
        "status": doc.get("status", ""),
        "location": doc.get("location", ""),
        "lastUpdate": _to_iso(doc.get("lastUpdate")),
        "deliveredAt": _to_iso(doc.get("deliveredAt")),
    }
    logger.info(f"   Result: Found | Status: {result['status']} | Location: {result['location']}")
    metrics.log_tool_call("getShipmentByTrackingNumber", True)
    return json.dumps(result)

def latency_status(parameters):
    tracking = _normalize_tracking(parameters.get("trackingNumber"))
    logger.info(f"⏱️ Tool: latencyStatus | Tracking: {tracking}")

    if not _is_valid_tracking(tracking):
        result = {"found": False, "errorCode": "INVALID_TRACKING_NUMBER"}
        logger.warning(f"   Result: Invalid tracking number")
        return json.dumps(result)

    doc = shipments.find_one({"trackingNumber": tracking}, {"_id": 0})
    if not doc:
        result = {"found": False, "errorCode": "NOT_FOUND"}
        logger.warning(f"   Result: Not found in database")
        metrics.log_tool_call("latencyStatus", False)
        return json.dumps(result)

    result = {
        "found": True,
        "trackingNumber": tracking,
        "latencyStatus": doc.get("latencyStatus", "NotDelayed"),
        "reason": doc.get("reason", None),
    }
    logger.info(f"   Result: Found | LatencyStatus: {result['latencyStatus']}")
    metrics.log_tool_call("latencyStatus", True)
    return json.dumps(result)

def update_delivery_address(parameters):
    tracking = _normalize_tracking(parameters.get("trackingNumber"))
    new_address = parameters.get("newAddress", "").strip()
    logger.info(f"📍 Tool: updateDeliveryAddress | Tracking: {tracking} | New Address: {new_address}")

    if not _is_valid_tracking(tracking):
        result = {"success": False, "errorCode": "INVALID_TRACKING_NUMBER"}
        logger.warning(f"   Result: Invalid tracking number")
        return json.dumps(result)

    if not new_address:
        result = {"success": False, "errorCode": "MISSING_ADDRESS"}
        logger.warning(f"   Result: No address provided")
        return json.dumps(result)

    doc = shipments.find_one({"trackingNumber": tracking})
    if not doc:
        result = {"success": False, "errorCode": "NOT_FOUND"}
        logger.warning(f"   Result: Not found in database")
        metrics.log_tool_call("updateDeliveryAddress", False)
        return json.dumps(result)

    # Cannot update address for delivered or cancelled shipments
    status = doc.get("status", "")
    if status in ["Delivered", "Cancelled", "Returned To Sender", "Lost"]:
        result = {"success": False, "errorCode": "CANNOT_UPDATE", "reason": f"Shipment status is {status}"}
        logger.warning(f"   Result: Cannot update - status is {status}")
        return json.dumps(result)

    # Update the address
    old_address = doc.get("deliveryAddress", "")
    shipments.update_one(
        {"trackingNumber": tracking},
        {"$set": {"deliveryAddress": new_address, "lastUpdate": datetime.now()}}
    )

    result = {
        "success": True,
        "trackingNumber": tracking,
        "oldAddress": old_address,
        "newAddress": new_address,
    }
    logger.info(f"   Result: Address updated successfully")
    metrics.log_tool_call("updateDeliveryAddress", True)
    return json.dumps(result)

# ---------- ElevenLabs ----------
client = ElevenLabs(api_key=api_key)
audio_interface = DefaultAudioInterface()

client_tools = ClientTools()
client_tools.register("logMessage", log_message)
client_tools.register("getShipmentByTrackingNumber", get_shipment_by_tracking_number)
client_tools.register("latencyStatus", latency_status)
client_tools.register("updateDeliveryAddress", update_delivery_address)

# ---------- Callbacks for transcription logging ----------
def on_user_transcript(transcript):
    """Called when user speech is transcribed"""
    print(f"\n🎤 YOU SAID: {transcript}")
    logger.info(f"User transcript: {transcript}")
    metrics.log_user_message()

def on_agent_response(response):
    """Called when agent responds"""
    print(f"🤖 AGENT: {response}")
    logger.info(f"Agent response: {response}")
    metrics.log_agent_message(response)

conversation = Conversation(
    client=client,
    agent_id=agent_id,
    requires_auth=True,
    audio_interface=audio_interface,
    client_tools=client_tools,
    callback_user_transcript=on_user_transcript,
    callback_agent_response=on_agent_response,
)

# Start keyboard listener in background thread
listener_thread = threading.Thread(target=keyboard_listener, daemon=True)
listener_thread.start()

print("Starting conversation... Press 'q' to end.")
print("Speak into your microphone to talk to the agent.")
print(f"Logs saved to: {os.path.abspath(os.path.join(LOG_DIR, 'agent.log'))}")
print("-" * 50)

logger.info("="*50)
logger.info("Conversation started")
conversation.start_session()

try:
    conversation.wait_for_session_end()
except KeyboardInterrupt:
    pass
finally:
    print("\nEnding conversation...")
    stop_flag.set()
    try:
        conversation.end_session()
    except:
        pass
    
    # Print and save metrics
    metrics.print_summary()
    metrics.save_to_db(metrics_collection)
    metrics.update_global_stats(global_metrics_collection)
    logger.info("Conversation ended by user")
    print("Conversation ended.")

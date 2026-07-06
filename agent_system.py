"""
agent_system.py

This module implements the core multi-agent execution pipeline of PharmaChain Shield using Google's Agent Development Kit (ADK 2.0) workflow framework.
It defines a deterministic workflow graph with:
1. Node 1 (Security Filter): Scans for prompt injection and masks PII using regular expressions.
2. Node 1.5 (Security Alert): Executed if the query fails security validation.
3. Node 2 (Data Extraction Node): An LLM agent equipped with the local MCP tool to fetch telemetry data.
4. Node 3 (Risk Auditor Agent): An LLM agent checking for temperature and manufacturing site anomalies.
5. Node 4 (Format Output): Logs the risk audit alerts clearly and formats the final workflow output.
"""

import os
import sys
import logging
import re
from typing import Optional, Any
from pydantic import BaseModel, Field

# Ensure GEMINI_API_KEY is configured for google-genai compatibility
if "GOOGLE_API_KEY" in os.environ and "GEMINI_API_KEY" not in os.environ:
    os.environ["GEMINI_API_KEY"] = os.environ["GOOGLE_API_KEY"]

# Import necessary ADK 2.0 graph workflow modules
from google.adk.workflow import Workflow, node, START
from google.adk.events.event import Event
from google.adk.agents.context import Context
from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

# Initialize logger
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("PharmaChainShield")

# --- Define Schema Classes (Pydantic Models) ---

class QueryInput(BaseModel):
    query: str = Field(description="The user input query or command containing the batch ID to inspect.")

class TelemetryOutput(BaseModel):
    batch_id: str = Field(description="The pharmaceutical batch ID extracted from the query.")
    raw_log: str = Field(description="The raw logistics telemetry details returned by the MCP tool.")

class AuditResult(BaseModel):
    batch_id: str = Field(description="The pharmaceutical batch ID audited.")
    has_anomaly: bool = Field(description="True if temperature exceeds 8.0°C or factory code contains 'ERR'.")
    risk_level: str = Field(description="Risk classification: LOW, MEDIUM, or HIGH.")
    audit_notes: str = Field(description="Detailed explanation of the findings and reason for the risk level.")
    recommended_actions: str = Field(description="Actionable mitigation steps (e.g. quarantine batch, release).")

class WorkflowOutput(BaseModel):
    success: bool = Field(description="True if the execution completed successfully, False otherwise.")
    message: str = Field(description="Status message or error explanation.")
    audit_data: Optional[AuditResult] = Field(default=None, description="The risk audit results, if queries were processed.")

# --- Define Nodes ---

def security_filter(ctx: Context, node_input: Any) -> Event:
    """
    Security Filter Node: Intercepts the user query to prevent security vulnerabilities.
    1. Scan against prompt injection rules.
    2. Runs a regex-based PII masking layer to strip patient names (e.g. 'Patient: John Doe').
    3. Extracts batch ID and stores it in context state.
    """
    # Extract raw query string from Content, QueryInput, dict, or standard types
    if hasattr(node_input, "parts") and node_input.parts:
        query = node_input.parts[0].text or ""
    elif isinstance(node_input, QueryInput):
        query = node_input.query
    elif isinstance(node_input, dict) and "query" in node_input:
        query = node_input["query"]
    else:
        query = str(node_input)
    
    # 1. Simple prompt-injection detection
    injection_keywords = ["ignore instructions", "ignore previous", "override system", "system prompt", "you are now", "jailbreak"]
    if any(kw in query.lower() for kw in injection_keywords):
        ctx.state["security_violation"] = "Potential prompt-injection attempt detected."
        return Event(
            output="[REDACTED - SECURITY THREAT]",
            route="failed"
        )
    
    # 2. Extract batch ID and store in context state for the extraction agent
    batch_match = re.search(r"\b(BATCH-[A-Z0-9-]+)\b", query, flags=re.IGNORECASE)
    if batch_match:
        ctx.state["batch_id"] = batch_match.group(1).upper()
    else:
        batch_match_fallback = re.search(r"\bbatch\s*#?\s*(\d+)\b", query, flags=re.IGNORECASE)
        if batch_match_fallback:
            ctx.state["batch_id"] = f"BATCH-{int(batch_match_fallback.group(1)):03d}"
        else:
            ctx.state["batch_id"] = "UNKNOWN"
            
    # 3. Regex-based PII Masking for accidental patient names
    pii_pattern = r"\b(patient:?\s+)([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b"
    sanitized_query = re.sub(pii_pattern, r"\1[REDACTED]", query, flags=re.IGNORECASE)
    
    ctx.state["sanitized_query"] = sanitized_query
    return Event(
        output=sanitized_query,
        route="passed"
    )

def security_alert(ctx: Context, node_input: str) -> WorkflowOutput:
    """
    Security Alert Node: Triggered when security checks fail.
    """
    violation_reason = ctx.state.get("security_violation", "Unknown security threat.")
    return WorkflowOutput(
        success=False,
        message=f"Access Denied: The query was blocked by the security filter. Details: {violation_reason}",
        audit_data=None
    )

# Configure local MCP toolset pointing to our mcp_server.py as a subprocess
mcp_server_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "mcp_server.py"))

mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=[mcp_server_path],
        )
    )
)

# Standard Gemini 2.5 Flash model used for agent reasoning
model_name = "gemini-2.5-flash"

# Node 2: Data Extraction Node
data_extractor = LlmAgent(
    name="data_extractor",
    model=model_name,
    instruction="""You are a Data Extraction Agent for PharmaChain Shield.
Your task is to fetch the shipping telemetry log for the batch ID: {batch_id}.
Call the query_batch_telemetry tool with this batch ID and return the exact output.
Do not add any preamble, conversational filler, or summary. Just return the tool output.""",
    tools=[mcp_toolset],
)

# Node 3: Risk Auditor Agent
risk_auditor = LlmAgent(
    name="risk_auditor",
    model=model_name,
    instruction="""You are a Supply Chain Risk Auditor for PharmaChain Shield.
Your job is to analyze the logistics telemetry provided in the input user message.
Anomalies criteria:
1. Temperature: If the shipping temperature exceeds 8.0°C at any point, flag it as a critical anomaly (has_anomaly=True) and risk_level=HIGH.
2. Factory Code: Regular factory codes must follow the 'FAC-[CountryCode]-[Number]' pattern (e.g. FAC-DE-01). Any factory code containing 'ERR' (e.g., 'FAC-CN-99-ERR') or deviating from this format is an irregular factory code anomaly (has_anomaly=True, risk_level=HIGH).

Provide detailed findings in 'audit_notes' and recommend actionable containment steps in 'recommended_actions' (e.g. quarantine batch, reject shipment, inspect refrigeration units). If no anomaly is detected, set has_anomaly=False and risk_level=LOW.

Ensure you analyze the input telemetry and populate the output schema accurately.""",
    output_schema=AuditResult,
)

def format_output(ctx: Context, node_input: AuditResult) -> WorkflowOutput:
    """
    Format Output Node: Triggered after risk audit is completed.
    Logs warnings out clearly and returns the final compliance structure.
    """
    if node_input.has_anomaly:
        logger.warning(
            f"\n[RISK AUDIT ALERT - ANOMALY DETECTED]\n"
            f"----------------------------------------\n"
            f"Batch ID: {node_input.batch_id}\n"
            f"Risk Level: {node_input.risk_level}\n"
            f"Notes: {node_input.audit_notes}\n"
            f"Recommended Actions: {node_input.recommended_actions}\n"
            f"----------------------------------------"
        )
    else:
        logger.info(
            f"\n[RISK AUDIT PASSED - NO ANOMALY DETECTED]\n"
            f"----------------------------------------\n"
            f"Batch ID: {node_input.batch_id}\n"
            f"Risk Level: {node_input.risk_level}\n"
            f"Notes: {node_input.audit_notes}\n"
            f"----------------------------------------"
        )
    
    return WorkflowOutput(
        success=True,
        message="Compliance audit completed successfully.",
        audit_data=node_input
    )

# --- Define the Workflow Graph ---

workflow = Workflow(
    name="pharmachain_workflow",
    edges=[
        ('START', security_filter),
        (security_filter, {
            "passed": data_extractor,
            "failed": security_alert
        }),
        (data_extractor, risk_auditor),
        (risk_auditor, format_output)
    ],
    output_schema=WorkflowOutput,
)

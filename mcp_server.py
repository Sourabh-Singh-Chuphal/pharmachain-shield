"""
mcp_server.py

This module implements a lightweight, local Model Context Protocol (MCP) server using the FastMCP library.
It serves as the secure data retrieval engine for the PharmaChain Shield system, scanning simulated
global pharmaceutical shipping logs stored in an in-memory SQLite database.

Architecture & Security:
- SQLite parameterized queries are used to prevent SQL injection attacks.
- FastMCP automatically manages the protocol handshake, JSON-RPC routing, and stdio transport.
- The query_batch_telemetry tool outputs single-line formatted strings containing telemetry parameters.
"""

import sqlite3
from mcp.server.fastmcp import FastMCP

# Initialize the FastMCP server named "PharmaChain-Telemetry-Server"
# This server exposes tools to the Agent system over standard input/output (stdio).
mcp = FastMCP("PharmaChain-Telemetry-Server")

def init_database():
    """
    Initializes an in-memory SQLite database and populates it with mock global
    pharmaceutical logistics telemetry records.
    """
    conn = sqlite3.connect(":memory:")
    cursor = conn.cursor()
    
    # Create the telemetry table containing critical transport variables
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS telemetry (
            batch_id TEXT PRIMARY KEY,
            supplier_id TEXT NOT NULL,
            factory_code TEXT NOT NULL,
            temperature_c REAL NOT NULL,
            status TEXT NOT NULL,
            cargo TEXT NOT NULL
        )
    """)
    
    # Populating mock data logs representing global shipments.
    # Note: BATCH-003 contains anomalies:
    # 1. Temperature fluctuates above 8.0°C (at 9.3°C)
    # 2. Irregular factory code (contains '-ERR') indicating potential facility issues.
    mock_logs = [
        ("BATCH-001", "SUP-9921", "FAC-DE-01", 4.5, "OPTIMAL", "COVID-19 Vaccines"),
        ("BATCH-002", "SUP-4412", "FAC-IN-03", 5.2, "OPTIMAL", "Insulin Batches"),
        ("BATCH-003", "SUP-7734", "FAC-CN-99-ERR", 9.3, "ANOMALOUS_TEMP_SPIKE", "Monoclonal Antibodies"),
        ("BATCH-004", "SUP-1082", "FAC-US-05", 3.8, "OPTIMAL", "Pediatric Antibiotics")
    ]
    
    cursor.executemany("""
        INSERT INTO telemetry (batch_id, supplier_id, factory_code, temperature_c, status, cargo)
        VALUES (?, ?, ?, ?, ?, ?)
    """, mock_logs)
    
    conn.commit()
    return conn

# Establish global connection to the in-memory database
db_conn = init_database()

@mcp.tool()
def query_batch_telemetry(batch_id: str) -> str:
    """
    Scans the pharmaceutical shipping logs for a specific batch ID and returns formatted telemetry.
    
    Args:
        batch_id: The unique pharmaceutical batch ID to query (e.g., 'BATCH-001').
    
    Returns:
        A single-line formatted telemetry report if found, otherwise an error message.
    """
    # Sanitize and prepare parameter
    sanitized_id = batch_id.strip().upper()
    
    cursor = db_conn.cursor()
    # Secure parameterized query prevents SQL injection attacks
    cursor.execute(
        "SELECT batch_id, supplier_id, factory_code, temperature_c, status, cargo FROM telemetry WHERE batch_id = ?",
        (sanitized_id,)
    )
    row = cursor.fetchone()
    
    if not row:
        return f"Error: Batch ID '{batch_id}' not found in the pharmaceutical logistics telemetry database."
    
    bid, supplier_id, factory_code, temp, status, cargo = row
    
    # Format telemetry parameters cleanly on the same line as requested by strict specs
    return f"Batch ID: {bid} | Supplier ID: {supplier_id} | Factory Code: {factory_code} | Temperature: {temp}°C | Status: {status} | Cargo: {cargo}"

if __name__ == "__main__":
    # Start the FastMCP server. By default, this uses standard input/output (stdio)
    # communication channels allowing seamless execution as a subprocess.
    mcp.run()

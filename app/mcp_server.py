"""
app/mcp_server.py

Identical copy of mcp_server.py placed in the package folder to ensure path resolution
succeeds when run through the ADK Web developer portal.
"""

import sqlite3
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("PharmaChain-Telemetry-Server")

def init_database():
    conn = sqlite3.connect(":memory:")
    cursor = conn.cursor()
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

db_conn = init_database()

@mcp.tool()
def query_batch_telemetry(batch_id: str) -> str:
    """
    Scans the pharmaceutical shipping logs for a specific batch ID and returns formatted telemetry.
    
    Args:
        batch_id: The unique pharmaceutical batch ID to query (e.g., 'BATCH-001').
    """
    sanitized_id = batch_id.strip().upper()
    cursor = db_conn.cursor()
    cursor.execute(
        "SELECT batch_id, supplier_id, factory_code, temperature_c, status, cargo FROM telemetry WHERE batch_id = ?",
        (sanitized_id,)
    )
    row = cursor.fetchone()
    if not row:
        return f"Error: Batch ID '{batch_id}' not found in the pharmaceutical logistics telemetry database."
    bid, supplier_id, factory_code, temp, status, cargo = row
    return f"Batch ID: {bid} | Supplier ID: {supplier_id} | Factory Code: {factory_code} | Temperature: {temp}°C | Status: {status} | Cargo: {cargo}"

if __name__ == "__main__":
    mcp.run()

"""
Standalone SQL Server Log Updater
Author: Stephen Stephan

Purpose:
    - Query Snowflake for current row counts
    - Update SQL Server ELT_CONTROL_LOG with actual Snowflake counts
    - Works WITHOUT needing CSV files (queries ELT_CONTROL for table list)

Use Case:
    - CSV files already archived
    - Need to update Rows_Loaded in SQL Server after the fact
    - Verify Snowflake counts match what was extracted

Usage:
    python update_sql_log.py
    python update_sql_log.py --tables AGENCY_ADDRESS BUSINESS_UNIT  # Specific tables only
"""

import os
import pyodbc
import snowflake.connector
from dotenv import load_dotenv
from datetime import datetime
import sys

# Load environment variables
load_dotenv()

# Configuration
SCHEMA = "LANDING"

# ---------------------------------------------------------
# SQL Server Connection
# ---------------------------------------------------------
def get_sql_connection():
    """Creates SQL Server connection."""
    server = os.getenv('SQL_SERVER')
    database = os.getenv('SQL_DATABASE')
    trusted = os.getenv('SQL_TRUSTED_CONNECTION', 'no').lower() in ['yes', 'true', '1']
    
    if trusted:
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"Trusted_Connection=yes;"
            f"TrustServerCertificate=yes;"
        )
    else:
        username = os.getenv('SQL_USERNAME')
        password = os.getenv('SQL_PASSWORD')
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"UID={username};"
            f"PWD={password};"
            f"TrustServerCertificate=yes;"
        )
    
    try:
        conn = pyodbc.connect(conn_str)
        print(f"✅ Connected to SQL Server: {server}.{database}")
        return conn
    except Exception as ex:
        print(f"❌ Failed to connect to SQL Server: {ex}")
        raise

# ---------------------------------------------------------
# Snowflake Connection
# ---------------------------------------------------------
def get_snowflake_connection():
    """Connect to Snowflake."""
    try:
        conn = snowflake.connector.connect(
            account=os.getenv('SNOWFLAKE_ACCOUNT'),
            user=os.getenv('SNOWFLAKE_USER'),
            password=os.getenv('SNOWFLAKE_PASSWORD'),
            warehouse=os.getenv('SNOWFLAKE_WAREHOUSE'),
            database=os.getenv('SNOWFLAKE_DATABASE'),
            schema=SCHEMA,
            role=os.getenv('SNOWFLAKE_ROLE'),
            authenticator=os.getenv('SNOWFLAKE_AUTHENTICATOR', 'snowflake')
        )
        print(f"✅ Connected to Snowflake: {os.getenv('SNOWFLAKE_DATABASE')}.{SCHEMA}")
        return conn
    except Exception as ex:
        print(f"❌ Failed to connect to Snowflake: {ex}")
        raise

# ---------------------------------------------------------
# Get Table List from SQL Server ELT_CONTROL
# ---------------------------------------------------------
def get_tables_from_control(sql_conn, specific_tables=None):
    """
    Get list of active tables from ELT_CONTROL.
    
    Args:
        sql_conn: SQL Server connection
        specific_tables: Optional list of specific table names to process
    
    Returns:
        List of table names
    """
    cursor = sql_conn.cursor()
    
    if specific_tables:
        placeholders = ','.join(['?' for _ in specific_tables])
        query = f"""
            SELECT DISTINCT Table_Name
            FROM dbo.ELT_CONTROL
            WHERE Is_Active = 1
              AND Table_Name IN ({placeholders})
            ORDER BY Table_Name
        """
        cursor.execute(query, specific_tables)
    else:
        query = """
            SELECT DISTINCT Table_Name
            FROM dbo.ELT_CONTROL
            WHERE Is_Active = 1
              AND to_migrate = 1
            ORDER BY Table_Name
        """
        cursor.execute(query)
    
    tables = [row[0] for row in cursor.fetchall()]
    cursor.close()
    
    print(f"📋 Found {len(tables)} table(s) in ELT_CONTROL:")
    for table in tables:
        print(f"   • {table}")
    
    return tables

# ---------------------------------------------------------
# Get Snowflake Row Counts
# ---------------------------------------------------------
def get_snowflake_counts(sf_conn, table_names):
    """Get current row counts from Snowflake."""
    print(f"\n📊 Querying Snowflake for current row counts...")
    
    snowflake_counts = {}
    cursor = sf_conn.cursor()
    
    for table_name in table_names:
        try:
            query = f'SELECT COUNT(*) FROM "{SCHEMA}"."{table_name}"'
            cursor.execute(query)
            result = cursor.fetchone()
            count = int(result[0]) if result else 0
            snowflake_counts[table_name] = count
            print(f"  🎯 {table_name:30} → {count:,} rows")
        except Exception as ex:
            print(f"  ❌ {table_name:30} → Error: {ex}")
            snowflake_counts[table_name] = None
    
    cursor.close()
    return snowflake_counts

# ---------------------------------------------------------
# Update SQL Server ELT_CONTROL_LOG
# ---------------------------------------------------------
def update_sql_server_log(sql_conn, snowflake_counts):
    """
    Update ELT_CONTROL_LOG with Snowflake row counts.
    
    Updates:
        - ELT_CONTROL_LOG.Rows_Loaded
        - ELT_CONTROL_LOG.End_Time_UTC
        - ELT_CONTROL.Last_Row_Count
        - ELT_CONTROL.Last_Successful_Run
        - ELT_CONTROL.UTC_Updated_Date
    """
    print("\n" + "="*60)
    print("📝 UPDATING SQL SERVER ELT_CONTROL_LOG")
    print("="*60)
    
    if not snowflake_counts:
        print("⚠️  No Snowflake counts to update")
        return False
    
    cursor = sql_conn.cursor()
    updated_count = 0
    failed_count = 0
    skipped_count = 0
    
    for table_name, rows_loaded in snowflake_counts.items():
        
        # Skip tables where Snowflake query failed
        if rows_loaded is None:
            print(f"  ⏭️  {table_name:30} - Skipped (Snowflake error)")
            skipped_count += 1
            continue
        
        try:
            # Get ELT_CONTROL_ID
            cursor.execute("""
                SELECT ELT_CONTROL_ID 
                FROM dbo.ELT_CONTROL 
                WHERE Table_Name = ? AND Is_Active = 1
            """, table_name)
            
            result = cursor.fetchone()
            
            if not result:
                print(f"  ⚠️  {table_name:30} - Not found in ELT_CONTROL")
                failed_count += 1
                continue
            
            elt_control_id = result[0]
            
            # Check if a log entry exists
            cursor.execute("""
                SELECT COUNT(*)
                FROM dbo.ELT_CONTROL_LOG
                WHERE ELT_CONTROL_ID = ?
            """, elt_control_id)
            
            log_exists = cursor.fetchone()[0] > 0
            
            if not log_exists:
                print(f"  ⚠️  {table_name:30} - No log entry exists")
                failed_count += 1
                continue
            
            # Update the most recent log entry
            cursor.execute("""
                UPDATE dbo.ELT_CONTROL_LOG
                SET Rows_Loaded = ?,
                    End_Time_UTC = SYSUTCDATETIME()
                WHERE ELT_CONTROL_ID = ?
                  AND ELT_CONTROL_LOG_ID = (
                      SELECT MAX(ELT_CONTROL_LOG_ID) 
                      FROM dbo.ELT_CONTROL_LOG 
                      WHERE ELT_CONTROL_ID = ?
                  );
            """, rows_loaded, elt_control_id, elt_control_id)
            
            rows_affected = cursor.rowcount
            
            # Update ELT_CONTROL table
            cursor.execute("""
                UPDATE dbo.ELT_CONTROL
                SET Last_Row_Count = ?,
                    Last_Successful_Run = GETUTCDATE(),
                    UTC_Updated_Date = GETUTCDATE()
                WHERE ELT_CONTROL_ID = ?;
            """, rows_loaded, elt_control_id)
            
            sql_conn.commit()
            
            if rows_affected > 0:
                print(f"  ✅ {table_name:30} - Updated with {rows_loaded:,} rows")
                updated_count += 1
            else:
                print(f"  ⚠️  {table_name:30} - No rows affected")
                failed_count += 1
            
        except Exception as ex:
            print(f"  ❌ {table_name:30} - Error: {ex}")
            failed_count += 1
            sql_conn.rollback()
    
    cursor.close()
    
    # Summary
    print(f"\n📊 Update Summary:")
    print(f"   ✅ Successfully updated: {updated_count}")
    print(f"   ❌ Failed: {failed_count}")
    print(f"   ⏭️  Skipped: {skipped_count}")
    
    return failed_count == 0

# ---------------------------------------------------------
# Show Current Log Status
# ---------------------------------------------------------
def show_current_log_status(sql_conn):
    """Display current ELT_CONTROL_LOG entries."""
    print("\n📋 CURRENT ELT_CONTROL_LOG STATUS")
    print("-" * 80)
    
    cursor = sql_conn.cursor()
    
    cursor.execute("""
        SELECT 
            c.Table_Name,
            l.Rows_Extracted,
            l.Rows_Loaded,
            CASE 
                WHEN l.Rows_Loaded IS NULL THEN 'NULL'
                WHEN l.Rows_Loaded = l.Rows_Extracted THEN 'Match'
                ELSE 'Mismatch'
            END AS Status,
            l.Created_Date_UTC
        FROM dbo.ELT_CONTROL_LOG l
        JOIN dbo.ELT_CONTROL c ON l.ELT_CONTROL_ID = c.ELT_CONTROL_ID
        WHERE l.ELT_CONTROL_LOG_ID IN (
            SELECT MAX(ELT_CONTROL_LOG_ID)
            FROM dbo.ELT_CONTROL_LOG
            GROUP BY ELT_CONTROL_ID
        )
        ORDER BY c.Table_Name
    """)
    
    results = cursor.fetchall()
    
    if not results:
        print("📭 No log entries found")
    else:
        print(f"\n{'Table Name':<30} {'Extracted':<12} {'Loaded':<12} {'Status':<12} {'Created'}")
        print("-" * 90)
        
        null_count = 0
        match_count = 0
        mismatch_count = 0
        
        for row in results:
            table = row[0]
            extracted = row[1] if row[1] is not None else 0
            loaded = row[2]
            status = row[3]
            created = row[4].strftime('%Y-%m-%d %H:%M') if row[4] else "N/A"
            
            # Format loaded value
            if loaded is None:
                loaded_str = "NULL"
                status_icon = "⚠️"
                null_count += 1
            elif loaded == extracted:
                loaded_str = f"{loaded:,}"
                status_icon = "✅"
                match_count += 1
            else:
                loaded_str = f"{loaded:,}"
                status_icon = "❌"
                mismatch_count += 1
            
            print(f"{table:<30} {extracted:<12,d} {loaded_str:<12} {status_icon} {status:<10} {created}")
        
        print(f"\nSummary: {match_count} matched, {mismatch_count} mismatched, {null_count} NULL")
    
    cursor.close()

# ---------------------------------------------------------
# Main Function
# ---------------------------------------------------------
def main(specific_tables=None):
    """Main execution."""
    print("\n" + "="*60)
    print("🔄 SQL SERVER LOG UPDATER")
    print("="*60)
    print(f"⏰ Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    try:
        # Connect to both systems
        sql_conn = get_sql_connection()
        sf_conn = get_snowflake_connection()
        
        # Show current status
        show_current_log_status(sql_conn)
        
        # Get table list from ELT_CONTROL
        tables = get_tables_from_control(sql_conn, specific_tables)
        
        if not tables:
            print("\n❌ No tables found to update")
            return False
        
        # Get Snowflake counts
        snowflake_counts = get_snowflake_counts(sf_conn, tables)
        
        # Update SQL Server log
        success = update_sql_server_log(sql_conn, snowflake_counts)
        
        # Show updated status
        print("\n" + "="*60)
        show_current_log_status(sql_conn)
        
        # Cleanup
        sql_conn.close()
        sf_conn.close()
        
        # Final message
        print("\n" + "="*60)
        if success:
            print("🎉 SQL SERVER LOG UPDATE COMPLETE!")
            print("   ✓ Queried Snowflake for current row counts")
            print("   ✓ Updated ELT_CONTROL_LOG.Rows_Loaded")
            print("   ✓ Updated ELT_CONTROL.Last_Row_Count")
        else:
            print("⚠️  SQL SERVER LOG UPDATE INCOMPLETE")
            print("   Check errors above")
        
        print("="*60 + "\n")
        
        return success
        
    except Exception as ex:
        print(f"\n❌ FATAL ERROR: {ex}")
        raise

# ---------------------------------------------------------
# Entry Point
# ---------------------------------------------------------
if __name__ == "__main__":
    # Parse command line arguments
    specific_tables = None
    
    if len(sys.argv) > 1:
        if sys.argv[1] == "--tables":
            specific_tables = sys.argv[2:]
            print(f"🎯 Processing specific tables: {', '.join(specific_tables)}")
        else:
            print("\nUsage:")
            print("  python update_sql_log.py                           # Update all tables")
            print("  python update_sql_log.py --tables TABLE1 TABLE2    # Update specific tables")
            sys.exit(1)
    
    main(specific_tables)

"""
Employment ELT Framework - Python Extractor
Author: Stephen Stephan

Purpose:
    - Connect to SQL Server
    - Read ELT_CONTROL metadata
    - Execute SQL_Query for tables marked to_migrate = 1
    - Write extracted data to CSV/Parquet
    - Call Mark_Table_Migrated to log results
"""

import os
import pyodbc
import pandas as pd
from dotenv import load_dotenv
from datetime import datetime
from pathlib import Path

# Load environment variables
load_dotenv()

# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

# ---------------------------------------------------------
# SQL Server Connection
# ---------------------------------------------------------
def get_sql_connection():
    """
    Creates SQL Server connection using either Trusted Connection or SQL Auth
    based on environment variable settings.
    """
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
# Fetch metadata rows to migrate
# ---------------------------------------------------------
def get_tables_to_migrate(conn):
    """
    Retrieves all tables marked for migration from ELT_CONTROL.
    """
    query = """
        SELECT 
            ELT_CONTROL_ID,
            Table_Name,
            SQL_Query
        FROM dbo.ELT_CONTROL
        WHERE to_migrate = 1 AND Is_Active = 1
        ORDER BY Sequence_Number;
    """
    try:
        df = pd.read_sql(query, conn)
        print(f"📋 Found {len(df)} table(s) to migrate")
        return df
    except Exception as ex:
        print(f"❌ Error reading ELT_CONTROL: {ex}")
        raise


# ---------------------------------------------------------
# Log migration result to SQL Server
# ---------------------------------------------------------
def log_migration_result(conn, elt_control_id, success, rows_extracted=None, rows_loaded=None, error_message=None):
    """
    Calls the Mark_Table_Migrated stored procedure to log the result.
    """
    try:
        cursor = conn.cursor()
        status = 'SUCCESS' if success else 'FAILED'
        cursor.execute(
            "EXEC dbo.Mark_Table_Migrated @ELT_CONTROL_ID = ?, @Status = ?, @Rows_Extracted = ?, @Rows_Loaded = ?, @Error_Message = ?",
            elt_control_id,
            status,
            rows_extracted,
            rows_loaded,
            error_message
        )
        conn.commit()
        cursor.close()
        status_icon = "✅ Success" if success else "❌ Failed"
        print(f"  {status_icon} - Logged to ELT_CONTROL_LOG")
    except Exception as ex:
        print(f"  ⚠️  Warning: Could not log to ELT_CONTROL_LOG: {ex}")


# ---------------------------------------------------------
# Execute extraction for a single table
# ---------------------------------------------------------
def extract_table(conn, elt_control_id, table_name, sql_query):
    """
    Extracts data from SQL Server and writes to CSV/Parquet.
    Logs the result to ELT_CONTROL_LOG.
    """
    print(f"\n{'='*60}")
    print(f"📦 Extracting: {table_name}")
    print(f"{'='*60}")
    
    try:
        # Extract data
        print(f"  Executing query...")
        df = pd.read_sql(sql_query, conn)
        rows = len(df)
        print(f"  ✅ Extracted {rows:,} rows")
        
        # Write to CSV
        csv_path = OUTPUT_DIR / f"{table_name}.csv"
        df.to_csv(csv_path, index=False)
        print(f"  💾 Saved to: {csv_path}")
        
        # Optional: Write to Parquet (more efficient for large datasets)
        # parquet_path = OUTPUT_DIR / f"{table_name}.parquet"
        # df.to_parquet(parquet_path, index=False)
        # print(f"  💾 Saved to: {parquet_path}")
        
        # Log success
        log_migration_result(conn, elt_control_id, success=True, rows_extracted=rows)
        
        return True
        
    except Exception as ex:
        error_msg = str(ex)
        print(f"  ❌ Error: {error_msg}")
        
        # Log failure
        log_migration_result(conn, elt_control_id, success=False, error_message=error_msg)
        
        return False


# ---------------------------------------------------------
# Main execution loop
# ---------------------------------------------------------
def main():
    """
    Main entry point for the extractor.
    """
    print("\n" + "="*60)
    print("🚀 Employment ELT Framework - Extractor")
    print("="*60)
    print(f"⏰ Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Status check
    print(f"📁 Output directory: {OUTPUT_DIR.absolute()}")
    
    try:
        # Connect to SQL Server
        conn = get_sql_connection()
        
        # Get tables to migrate
        metadata = get_tables_to_migrate(conn)
        
        if metadata.empty:
            print("\n⚠️  No tables marked for migration.")
            return
        
        # ⭐ FIXED: Dynamically get expected count instead of hardcoding
        expected_tables = len(metadata)
        print(f"🔍 Tables queued for migration: {expected_tables}")
        
        # Extract each table
        success_count = 0
        fail_count = 0
        
        for _, row in metadata.iterrows():
            result = extract_table(
                conn,
                row["ELT_CONTROL_ID"],
                row["Table_Name"],
                row["SQL_Query"]
            )
            if result:
                success_count += 1
            else:
                fail_count += 1
        
        # Summary with dynamic comparison
        print("\n" + "="*60)
        print("📊 EXTRACTION COMPLETE")
        print("="*60)
        print(f"  ✅ Successful: {success_count}")
        print(f"  ❌ Failed: {fail_count}")
        
        if success_count == expected_tables:
            print(f"\n🎉 SUCCESS: All {expected_tables} table(s) extracted!")
        elif success_count > 0:
            print(f"\n⚠️  Partial success: {success_count}/{expected_tables} table(s)")
        else:
            print(f"\n❌ FAILED: No tables were extracted successfully")
        
        # List generated files
        print(f"\n📁 Generated files:")
        csv_files = list(OUTPUT_DIR.glob("*.csv"))
        if csv_files:
            for csv_file in csv_files:
                size_kb = csv_file.stat().st_size / 1024
                print(f"   • {csv_file.name} ({size_kb:.1f} KB)")
        else:
            print("   (No CSV files generated)")
        
        print(f"\n📁 Output directory: {OUTPUT_DIR.absolute()}")
        print(f"⏰ Completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("="*60 + "\n")
        
        conn.close()
        
    except Exception as ex:
        print(f"\n❌ FATAL ERROR: {ex}")
        raise


if __name__ == "__main__":
    main()
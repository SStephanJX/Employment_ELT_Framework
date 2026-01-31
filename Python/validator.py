"""
ENHANCED Migration Validator with SQL Server Logging
Author: Stephen Stephan

Purpose:
    - Validate CSV vs Snowflake data integrity
    - Update SQL Server ELT_CONTROL_LOG with Snowflake row counts
    - Archive CSV files to output/archive/ upon successful validation
    - Clean up working directory after successful migration

Flow:
    1. Get CSV row counts
    2. Get Snowflake row counts
    3. Compare counts (validation)
    4. Update SQL Server ELT_CONTROL_LOG with Snowflake counts (NEW STEP)
    5. Archive CSV files (only if validation passed)
    6. Cleanup output directory

Schema Alignment:
    - ELT_CONTROL_LOG columns: Created_Date_UTC, End_Time_UTC
    - ELT_CONTROL columns: UTC_Created_Date, UTC_Updated_Date
"""

import os
import pyodbc
import snowflake.connector
from dotenv import load_dotenv
from datetime import datetime
from pathlib import Path
import pandas as pd
import shutil

# Load environment variables
load_dotenv()

# Configuration
OUTPUT_DIR = Path("output")
ARCHIVE_DIR = OUTPUT_DIR / "archive"
SCHEMA = "LANDING"

# ---------------------------------------------------------
# Setup Archive Directory
# ---------------------------------------------------------
def setup_archive():
    """Create archive directory if it doesn't exist."""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"📁 Archive directory: {ARCHIVE_DIR.absolute()}")

# ---------------------------------------------------------
# SQL Server Connection
# ---------------------------------------------------------
def get_sql_connection():
    """
    Creates SQL Server connection for updating ELT_CONTROL_LOG.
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
# Get CSV Row Counts (Source)
# ---------------------------------------------------------
def get_csv_row_counts():
    """Get row counts from all CSV files in output directory."""
    print("📁 Reading CSV files from output directory...")
    
    csv_counts = {}
    csv_files = list(OUTPUT_DIR.glob("*.csv"))
    
    if not csv_files:
        print(f"❌ No CSV files found in {OUTPUT_DIR}")
        return {}
    
    for csv_file in csv_files:
        try:
            # Read just the row count (efficient)
            df = pd.read_csv(csv_file)
            table_name = csv_file.stem.upper()
            csv_counts[table_name] = len(df)
            print(f"  📊 {table_name:30} CSV rows: {len(df):4d}")
        except Exception as ex:
            print(f"  ❌ Error reading {csv_file.name}: {ex}")
    
    print(f"✅ Found {len(csv_counts)} CSV files with data")
    return csv_counts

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
# Get Snowflake Row Counts (Target)
# ---------------------------------------------------------
def get_snowflake_counts(conn, table_names):
    """Get row counts from Snowflake tables."""
    print(f"\n📊 Querying Snowflake table counts...")
    
    snowflake_counts = {}
    cursor = conn.cursor()
    
    for table_name in table_names:
        try:
            query = f'SELECT COUNT(*) FROM "{SCHEMA}"."{table_name}"'
            cursor.execute(query)
            result = cursor.fetchone()
            count = int(result[0]) if result else 0
            snowflake_counts[table_name] = count
            print(f"  🎯 {table_name:30} Snowflake rows: {count:4d}")
        except Exception as ex:
            print(f"  ❌ Error querying {table_name}: {ex}")
            snowflake_counts[table_name] = 0
    
    cursor.close()
    return snowflake_counts

# ---------------------------------------------------------
# Compare CSV vs Snowflake
# ---------------------------------------------------------
def compare_counts(csv_counts, snowflake_counts):
    """Compare CSV (source) vs Snowflake (target) row counts."""
    print("\n" + "="*60)
    print("🔍 CSV vs SNOWFLAKE COMPARISON")
    print("="*60)
    
    all_tables = sorted(set(csv_counts.keys()) | set(snowflake_counts.keys()))
    
    if not all_tables:
        print("❌ No tables to compare!")
        return False, 0, 0
    
    total_csv = 0
    total_snowflake = 0
    all_match = True
    
    print("\nTable                  CSV Rows  Snowflake Rows  Status")
    print("-" * 60)
    
    for table_name in all_tables:
        csv_count = csv_counts.get(table_name, 0)
        sf_count = snowflake_counts.get(table_name, 0)
        
        total_csv += csv_count
        total_snowflake += sf_count
        
        if csv_count == sf_count:
            status = "✅ MATCH"
        else:
            status = "❌ MISMATCH"
            all_match = False
        
        print(f"{table_name:22} {csv_count:9d} {sf_count:15d}  {status}")
    
    return all_match, total_csv, total_snowflake

# ---------------------------------------------------------
# NEW STEP: Update SQL Server ELT_CONTROL_LOG
# ---------------------------------------------------------
def update_sql_server_log(sql_conn, snowflake_counts):
    """
    Update ELT_CONTROL_LOG in SQL Server with Snowflake row counts.
    
    This step logs the actual Rows_Loaded from Snowflake back to SQL Server
    for each table that was successfully migrated.
    
    Updates:
        - ELT_CONTROL_LOG.Rows_Loaded (bigint)
        - ELT_CONTROL_LOG.End_Time_UTC (datetime2)
        - ELT_CONTROL.Last_Row_Count (int)
        - ELT_CONTROL.Last_Successful_Run (datetime)
        - ELT_CONTROL.UTC_Updated_Date (datetime)
    
    Args:
        sql_conn: SQL Server connection
        snowflake_counts: Dictionary of {table_name: row_count}
    
    Returns:
        Boolean indicating success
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
    
    for table_name, rows_loaded in snowflake_counts.items():
        try:
            # First, get the ELT_CONTROL_ID for this table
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
            
            # Update the most recent log entry with Rows_Loaded and End_Time_UTC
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
            
            # Also update the ELT_CONTROL table itself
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
                print(f"  ⚠️  {table_name:30} - No log entry found to update")
                failed_count += 1
            
        except Exception as ex:
            print(f"  ❌ {table_name:30} - Error: {ex}")
            failed_count += 1
            sql_conn.rollback()
    
    cursor.close()
    
    # Summary
    print(f"\n📊 SQL Server Update Summary:")
    print(f"   ✅ Successfully updated: {updated_count}")
    print(f"   ❌ Failed: {failed_count}")
    
    return failed_count == 0

# ---------------------------------------------------------
# Archive CSV Files
# ---------------------------------------------------------
def archive_csv_files(all_match):
    """
    Move CSV files to archive directory after successful validation.
    
    Args:
        all_match: Boolean indicating if validation passed
    """
    if not all_match:
        print("\n⚠️  Validation failed - skipping archiving")
        return False
    
    csv_files = list(OUTPUT_DIR.glob("*.csv"))
    
    if not csv_files:
        print("\n📭 No CSV files to archive")
        return True
    
    print(f"\n🗄️  Archiving {len(csv_files)} CSV files...")
    
    archived_count = 0
    failed_count = 0
    
    for csv_file in csv_files:
        try:
            # Create destination path
            dest_path = ARCHIVE_DIR / csv_file.name
            
            # Add timestamp to avoid overwriting
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            archive_name = f"{csv_file.stem}_{timestamp}{csv_file.suffix}"
            final_dest = ARCHIVE_DIR / archive_name
            
            # Move file
            shutil.move(str(csv_file), str(final_dest))
            print(f"  📦 Archived: {csv_file.name} → {archive_name}")
            archived_count += 1
            
        except Exception as ex:
            print(f"  ❌ Failed to archive {csv_file.name}: {ex}")
            failed_count += 1
    
    print(f"\n📊 Archiving complete:")
    print(f"   ✅ Successfully archived: {archived_count}")
    print(f"   ❌ Failed: {failed_count}")
    
    return failed_count == 0

# ---------------------------------------------------------
# Clean Empty Output Directory
# ---------------------------------------------------------
def cleanup_output_dir():
    """Remove empty output directory after archiving."""
    try:
        # Check if directory is empty (except archive folder)
        items = [item for item in OUTPUT_DIR.iterdir() if item.name != 'archive']
        
        if not items:
            # Try to remove directory (might fail if not empty)
            try:
                OUTPUT_DIR.rmdir()
                print(f"🧹 Cleaned up empty output directory: {OUTPUT_DIR}")
            except:
                pass  # Directory not empty, that's fine
        else:
            print(f"📁 Output directory not empty, keeping: {len(items)} item(s) remain")
            
    except Exception as ex:
        print(f"⚠️  Cleanup warning: {ex}")

# ---------------------------------------------------------
# Generate Validation Report
# ---------------------------------------------------------
def generate_report(all_match, total_csv, total_snowflake, sql_update_success, archive_success):
    """Generate final validation report."""
    print("\n" + "="*60)
    print("📋 FINAL VALIDATION REPORT")
    print("="*60)
    
    print(f"📅 Validation Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"🎯 Target Schema: {os.getenv('SNOWFLAKE_DATABASE')}.{SCHEMA}")
    
    print(f"\n📊 DATA VALIDATION:")
    print(f"   ✅ CSV Total Rows: {total_csv:,}")
    print(f"   ✅ Snowflake Total Rows: {total_snowflake:,}")
    
    if total_csv == total_snowflake:
        print(f"   🎯 Row Counts: ✅ PERFECT MATCH ({total_csv:,} rows)")
    else:
        print(f"   🎯 Row Counts: ❌ MISMATCH ({total_csv:,} vs {total_snowflake:,})")
    
    print(f"\n📝 SQL SERVER LOG UPDATE:")
    if sql_update_success:
        print(f"   ✅ ELT_CONTROL_LOG updated successfully")
    else:
        print(f"   ⚠️  ELT_CONTROL_LOG update had issues")
    
    print(f"\n🗄️  ARCHIVING STATUS:")
    if all_match and archive_success:
        print(f"   ✅ CSV files archived to: {ARCHIVE_DIR}")
    elif all_match:
        print(f"   ⚠️  CSV files partially archived")
    else:
        print(f"   ⚠️  Archiving skipped (validation failed)")
    
    print(f"\n🏁 OVERALL STATUS:")
    if all_match:
        if sql_update_success and archive_success:
            print("   🎉 COMPLETE SUCCESS: Data validated, logged, and archived!")
        elif sql_update_success:
            print("   ✅ DATA SUCCESS: Validation and logging passed (archiving had issues)")
        else:
            print("   ⚠️  PARTIAL SUCCESS: Validation passed but logging had issues")
    else:
        print("   ❌ VALIDATION FAILED: Data integrity issues found")
    
    print(f"\n⏰ Completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*60 + "\n")
    
    return all_match and sql_update_success and archive_success

# ---------------------------------------------------------
# Main Validation Function (ENHANCED)
# ---------------------------------------------------------
def validate_and_archive():
    """
    Complete validation and archiving process with SQL Server logging.
    
    NEW FLOW:
    1. Get CSV counts
    2. Get Snowflake counts
    3. Compare counts (validation)
    4. Update SQL Server ELT_CONTROL_LOG (NEW!)
    5. Archive CSV files
    6. Cleanup
    """
    print("\n" + "="*60)
    print("🚀 ENHANCED MIGRATION VALIDATOR")
    print("="*60)
    print(f"⏰ Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Setup
    setup_archive()
    
    # Step 1: Get CSV counts
    csv_counts = get_csv_row_counts()
    if not csv_counts:
        return False
    
    # Step 2: Get Snowflake counts
    try:
        sf_conn = get_snowflake_connection()
        snowflake_counts = get_snowflake_counts(sf_conn, csv_counts.keys())
        sf_conn.close()
    except:
        return False
    
    # Step 3: Compare
    all_match, total_csv, total_snowflake = compare_counts(csv_counts, snowflake_counts)
    
    # Step 4: Update SQL Server LOG (NEW STEP!)
    sql_update_success = False
    if all_match:
        try:
            sql_conn = get_sql_connection()
            sql_update_success = update_sql_server_log(sql_conn, snowflake_counts)
            sql_conn.close()
        except Exception as ex:
            print(f"\n❌ Failed to update SQL Server log: {ex}")
            sql_update_success = False
    else:
        print("\n⚠️  Skipping SQL Server log update (validation failed)")
    
    # Step 5: Archive if validation passed
    archive_success = False
    if all_match:
        archive_success = archive_csv_files(all_match)
        if archive_success:
            cleanup_output_dir()
    
    # Step 6: Generate final report
    overall_success = generate_report(
        all_match, 
        total_csv, 
        total_snowflake, 
        sql_update_success,
        archive_success
    )
    
    return overall_success

# ---------------------------------------------------------
# Quick Status Check
# ---------------------------------------------------------
def check_archive_status():
    """Check what's in the archive directory."""
    print("\n📋 ARCHIVE STATUS CHECK")
    print("-" * 40)
    
    if not ARCHIVE_DIR.exists():
        print("❌ Archive directory does not exist")
        return
    
    archived_files = list(ARCHIVE_DIR.glob("*.csv"))
    
    if not archived_files:
        print("📭 Archive is empty")
        return
    
    print(f"📁 Archive contains {len(archived_files)} file(s):")
    for file in sorted(archived_files)[:10]:  # Show first 10
        size_mb = file.stat().st_size / (1024 * 1024)
        print(f"  • {file.name} ({size_mb:.2f} MB)")
    
    if len(archived_files) > 10:
        print(f"  ... and {len(archived_files) - 10} more")

# ---------------------------------------------------------
# Check SQL Server Log Status
# ---------------------------------------------------------
def check_sql_log_status():
    """Check recent entries in ELT_CONTROL_LOG."""
    print("\n📋 SQL SERVER LOG STATUS CHECK")
    print("-" * 80)
    
    try:
        sql_conn = get_sql_connection()
        cursor = sql_conn.cursor()
        
        # Get recent log entries with correct column names
        cursor.execute("""
            SELECT TOP 15
                c.Table_Name,
                l.Rows_Extracted,
                l.Rows_Loaded,
                l.Status,
                l.Start_Time_UTC,
                l.End_Time_UTC,
                l.Created_Date_UTC
            FROM dbo.ELT_CONTROL_LOG l
            JOIN dbo.ELT_CONTROL c ON l.ELT_CONTROL_ID = c.ELT_CONTROL_ID
            ORDER BY l.Created_Date_UTC DESC
        """)
        
        results = cursor.fetchall()
        
        if not results:
            print("📭 No log entries found")
        else:
            print(f"\n{'Table Name':<25} {'Extracted':<12} {'Loaded':<12} {'Status':<10} {'Created'}")
            print("-" * 80)
            for row in results:
                table = row[0] or "N/A"
                extracted = row[1] if row[1] is not None else 0
                loaded = row[2] if row[2] is not None else "NULL"
                loaded_str = f"{loaded:,}" if isinstance(loaded, int) else str(loaded)
                status = row[3] or "N/A"
                created = row[6].strftime('%Y-%m-%d %H:%M:%S') if row[6] else "N/A"
                print(f"{table:<25} {extracted:<12,d} {loaded_str:<12} {status:<10} {created}")
        
        cursor.close()
        sql_conn.close()
        
    except Exception as ex:
        print(f"❌ Error checking SQL log: {ex}")

# ---------------------------------------------------------
# Compare Before/After SQL Log
# ---------------------------------------------------------
def compare_log_before_after():
    """Show before/after comparison of Rows_Loaded values."""
    print("\n📋 ROWS_LOADED BEFORE/AFTER COMPARISON")
    print("-" * 60)
    
    try:
        sql_conn = get_sql_connection()
        cursor = sql_conn.cursor()
        
        # Check for NULL vs non-NULL Rows_Loaded
        cursor.execute("""
            SELECT 
                c.Table_Name,
                l.Rows_Extracted,
                l.Rows_Loaded,
                CASE 
                    WHEN l.Rows_Loaded IS NULL THEN 'Not Updated'
                    WHEN l.Rows_Loaded = l.Rows_Extracted THEN 'Match'
                    ELSE 'Mismatch'
                END AS Validation_Status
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
            print(f"\n{'Table Name':<30} {'Extracted':<12} {'Loaded':<12} {'Status'}")
            print("-" * 70)
            for row in results:
                table = row[0] or "N/A"
                extracted = row[1] if row[1] is not None else 0
                loaded = row[2] if row[2] is not None else "NULL"
                status = row[3] or "N/A"
                
                # Format loaded value
                if loaded == "NULL":
                    loaded_str = "NULL"
                    status_icon = "⚠️"
                elif loaded == extracted:
                    loaded_str = f"{loaded:,}"
                    status_icon = "✅"
                else:
                    loaded_str = f"{loaded:,}"
                    status_icon = "❌"
                
                print(f"{table:<30} {extracted:<12,d} {loaded_str:<12} {status_icon} {status}")
        
        cursor.close()
        sql_conn.close()
        
    except Exception as ex:
        print(f"❌ Error: {ex}")

# ---------------------------------------------------------
# Main Function
# ---------------------------------------------------------
def main():
    """Main execution."""
    success = validate_and_archive()
    
    # Show archive status
    if success:
        check_archive_status()
        check_sql_log_status()
    
    # Final message
    print("\n" + "="*60)
    if success:
        print("🎉 MIGRATION CYCLE COMPLETE!")
        print("   ✓ Data extracted from SQL Server")
        print("   ✓ Data loaded to Snowflake")
        print("   ✓ Data validated (CSV vs Snowflake)")
        print("   ✓ SQL Server logs updated")
        print("   ✓ CSV files archived")
    else:
        print("⚠️  MIGRATION CYCLE INCOMPLETE")
        print("   Check validation errors above")
    
    print("="*60 + "\n")
    
    return success

# ---------------------------------------------------------
# Command Line Options
# ---------------------------------------------------------
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        
        if command == "validate":
            print("\n🔍 Running validation only...")
            success = validate_and_archive()
            
        elif command == "update-log":
            print("\n📝 Updating SQL Server log with Snowflake counts...")
            # Get Snowflake counts and update SQL Server
            csv_counts = get_csv_row_counts()
            if csv_counts:
                try:
                    sf_conn = get_snowflake_connection()
                    snowflake_counts = get_snowflake_counts(sf_conn, csv_counts.keys())
                    sf_conn.close()
                    
                    sql_conn = get_sql_connection()
                    update_sql_server_log(sql_conn, snowflake_counts)
                    sql_conn.close()
                    
                    check_sql_log_status()
                except Exception as ex:
                    print(f"❌ Error: {ex}")
            
        elif command == "archive":
            print("\n🗄️  Archiving existing CSV files...")
            setup_archive()
            archive_success = archive_csv_files(True)
            check_archive_status()
            
        elif command == "status":
            print("\n📋 Checking archive status...")
            check_archive_status()
            
        elif command == "log-status":
            print("\n📋 Checking SQL Server log status...")
            check_sql_log_status()
            
        elif command == "compare":
            print("\n📊 Comparing before/after Rows_Loaded...")
            compare_log_before_after()
            
        elif command == "clean":
            print("\n🧹 Cleaning up output directory...")
            cleanup_output_dir()
            
        else:
            print(f"\n❌ Unknown command: {command}")
            print("\nAvailable commands:")
            print("  validate    - Run full validation and archiving")
            print("  update-log  - Update SQL Server log with Snowflake counts")
            print("  archive     - Archive CSV files without validation")
            print("  status      - Check archive status")
            print("  log-status  - Check SQL Server log status")
            print("  compare     - Compare Rows_Extracted vs Rows_Loaded")
            print("  clean       - Clean up output directory")
    else:
        # Run full process
        main()
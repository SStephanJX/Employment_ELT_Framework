# run_elt.py
import subprocess
import sys

def run_elt():
    print("🚀 Running Complete ELT Pipeline...")
    
    steps = [
        ("📤 Extracting from SQL Server...", "python extractor.py"),
        ("📥 Loading to Snowflake...", "python loader.py"), 
        ("🔍 Validating + Archiving...", "python validator.py")
    ]
    
    for description, command in steps:
        print(f"\n{description}")
        result = subprocess.run(command, shell=True)
        if result.returncode != 0:
            print(f"❌ Step failed: {description}")
            return False
    
    print("\n🎉 ELT Pipeline Complete!")
    return True

if __name__ == "__main__":
    success = run_elt()
    sys.exit(0 if success else 1)
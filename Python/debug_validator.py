# Create debug_validator.py
import sys
print("Python is running...")

try:
    print("Attempting to import validator_enhanced...")
    import Python.validator as validator
    print("Import successful!")
    
    print("Calling main()...")
    result = validator.main()
    print(f"Main returned: {result}")
    
except Exception as e:
    print(f"ERROR: {e}")
    import traceback
    traceback.print_exc()
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness
sys.exit(asyncio.run(harness.run([a for a in sys.argv[1:] if a])))

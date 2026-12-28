"""Starts VOSA's own copy of ComfyUI with the Python of the installed one. That Python always looks into the installed ComfyUI first, so the search path is put right here. comfy_run.py <program folder> <package folder> <arguments>"""
import runpy
import sys

core, extra = sys.argv[1:3]
sys.path[:] = [core, extra] + [p for p in sys.path if not p.rstrip("\\/").lower().endswith("comfyui")]
sys.argv = [core + "/main.py", *sys.argv[3:]]
runpy.run_path(sys.argv[0], run_name="__main__")

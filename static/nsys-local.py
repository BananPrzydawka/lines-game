import sys
import os
import argparse
from pathlib import Path
import torch

# Resolve paths based on your structure
local_dir = Path(__file__).parent
sys.path.append(str(local_dir))

# Configuration and core logic imports
from config import host_logs
from test_utils import execute_training_loop


def run_local_pytorch_profiler(keep_old_logs: bool):
    """Local fallback runner for framework-level verification"""
    print("--- Executing with PyTorch Profiler Locally ---")
    local_tb_dir = Path(host_logs) / "tb_logs"
    
    if not keep_old_logs and local_tb_dir.exists():
        import shutil
        shutil.rmtree(local_tb_dir)
    local_tb_dir.mkdir(parents=True, exist_ok=True)
    
    with torch.profiler.profile(
        activities=[torch.profiler.ProfilerActivity.CPU, torch.profiler.ProfilerActivity.CUDA],
        schedule=torch.profiler.schedule(wait=1, warmup=1, active=1, repeat=1),
        on_trace_ready=torch.profiler.tensorboard_trace_handler(str(local_tb_dir)),
        record_shapes=True,
        profile_memory=True,
        with_stack=False
    ) as prof:
        execute_training_loop(prof=prof)
    print(f"PyTorch trace saved locally to: {local_tb_dir}")


def main():
    parser = argparse.ArgumentParser(description="Local Profiler Testing Harness")
    parser.add_argument("--profiler", type=str, default="none", choices=["none", "pytorch"])
    parser.add_argument("--keep-old-logs", action="store_true")
    args = parser.parse_args()

    profiler = args.profiler.lower()

    if profiler == "pytorch":
        run_local_pytorch_profiler(args.keep_old_logs)
    else:
        # Standard execution run context
        # When running under 'nsys profile', this branch executes your pure workload
        print("--- Executing Workload Block ---")
        
        # Explicit initialization gate for local user-space hooking
        torch.cuda.init()
        
        # Manually force-start driver hooks to capture eager operations
        torch.cuda.cudart().cudaProfilerStart()
        
        execute_training_loop()
        
        # Flush driver queues completely before process shutdown
        torch.cuda.cudart().cudaProfilerStop()


if __name__ == "__main__":
    main()
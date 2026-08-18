#!/usr/bin/env python3
"""
RAG Agent Tool - Development Server Runner
Starts both backend (FastAPI/Uvicorn) and frontend (Vite) servers concurrently.
"""

import os
import sys
import subprocess
import signal
import argparse
import time
from pathlib import Path
from dotenv import load_dotenv

# Color codes for terminal output
class Colors:
    BACKEND = '\033[94m'  # Blue
    FRONTEND = '\033[92m'  # Green
    INFO = '\033[93m'  # Yellow
    ERROR = '\033[91m'  # Red
    RESET = '\033[0m'  # Reset
    BOLD = '\033[1m'

def print_colored(prefix, message, color):
    """Print colored output with prefix."""
    print(f"{color}{prefix}{Colors.RESET} {message}")

def check_python_dependencies():
    """Check if required Python packages are installed."""
    try:
        import fastapi
        import uvicorn
        return True
    except ImportError as e:
        print_colored("[ERROR]", f"Missing Python dependencies: {e}", Colors.ERROR)
        print_colored("[INFO]", "Run: pip install -r requirements.txt", Colors.INFO)
        return False

def check_node_dependencies(frontend_dir):
    """Check if Node.js dependencies are installed."""
    node_modules = frontend_dir / "node_modules"
    if not node_modules.exists():
        print_colored("[WARNING]", "Frontend dependencies not installed", Colors.INFO)
        print_colored("[INFO]", f"Run: cd {frontend_dir} && npm install", Colors.INFO)
        return False
    return True

def check_node_installed():
    """Check if Node.js and npm are installed."""
    try:
        subprocess.run(["node", "--version"], capture_output=True, check=True, shell=True)
        subprocess.run(["npm", "--version"], capture_output=True, check=True, shell=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        print_colored("[ERROR]", "Node.js or npm not found. Please install Node.js.", Colors.ERROR)
        return False

def run_backend(host, port, reload):
    """Start the FastAPI backend server."""
    # Try to use venv python if available
    project_root = Path(__file__).parent.absolute()
    venv_python = project_root / "venv" / "Scripts" / "python.exe"
    
    python_exe = str(venv_python) if venv_python.exists() else sys.executable
    
    if venv_python.exists():
        print_colored("[INFO]", f"Using venv Python: {venv_python}", Colors.INFO)
    
    cmd = [
        python_exe, "-m", "uvicorn",
        "server.main:app",
        "--host", host,
        "--port", str(port)
    ]
    if reload:
        cmd.append("--reload")
    
    print_colored("[BACKEND]", f"Starting on http://{host}:{port}", Colors.BACKEND)
    
    # On Windows, use CREATE_NEW_PROCESS_GROUP to allow graceful shutdown
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=creationflags
    )
    
    return process

def run_frontend(frontend_dir):
    """Start the Vite frontend dev server."""
    cmd = ["npm", "run", "dev"]
    
    print_colored("[FRONTEND]", f"Starting Vite dev server in {frontend_dir}", Colors.FRONTEND)
    
    # On Windows, use CREATE_NEW_PROCESS_GROUP to allow graceful shutdown and shell=True for npm
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    use_shell = sys.platform == "win32"
    
    process = subprocess.Popen(
        cmd,
        cwd=str(frontend_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        shell=use_shell,
        creationflags=creationflags
    )
    
    return process

def stream_output(process, prefix, color):
    """Stream output from a subprocess with colored prefix."""
    try:
        for line in iter(process.stdout.readline, ''):
            if line:
                print_colored(prefix, line.rstrip(), color)
    except Exception as e:
        print_colored("[ERROR]", f"Error reading output: {e}", Colors.ERROR)

def terminate_process(process, name):
    """Gracefully terminate a process."""
    if process and process.poll() is None:
        print_colored("[INFO]", f"Stopping {name}...", Colors.INFO)
        try:
            if sys.platform == "win32":
                # On Windows, send CTRL_BREAK_EVENT
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                process.terminate()
            
            # Wait up to 5 seconds for graceful shutdown
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                print_colored("[WARNING]", f"{name} didn't stop gracefully, forcing...", Colors.INFO)
                process.kill()
                process.wait()
        except Exception as e:
            print_colored("[ERROR]", f"Error stopping {name}: {e}", Colors.ERROR)

def main():
    parser = argparse.ArgumentParser(
        description="Run RAG Agent Tool development servers"
    )
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="Run only the backend server"
    )
    parser.add_argument(
        "--frontend-only",
        action="store_true",
        help="Run only the frontend server"
    )
    parser.add_argument(
        "--backend-port",
        type=int,
        help="Backend server port (default: from env or 8000)"
    )
    parser.add_argument(
        "--backend-host",
        type=str,
        help="Backend server host (default: 0.0.0.0)"
    )
    parser.add_argument(
        "--no-reload",
        action="store_true",
        help="Disable auto-reload for backend"
    )
    
    args = parser.parse_args()
    
    # Get project root directory
    project_root = Path(__file__).parent.absolute()
    frontend_dir = project_root / "frontend"
    
    # Load environment variables
    env_file = project_root / ".env"
    if env_file.exists():
        load_dotenv(env_file)
        print_colored("[INFO]", f"Loaded environment from {env_file}", Colors.INFO)
    else:
        print_colored("[WARNING]", f"No .env file found at {env_file}", Colors.INFO)
    
    # Get configuration
    backend_host = args.backend_host or os.getenv("BACKEND_HOST", "0.0.0.0")
    backend_port = args.backend_port or int(os.getenv("BACKEND_PORT", "8000"))
    reload = not args.no_reload
    
    # Validate setup
    run_backend_server = not args.frontend_only
    run_frontend_server = not args.backend_only
    
    if run_backend_server and not check_python_dependencies():
        sys.exit(1)
    
    if run_frontend_server:
        if not check_node_installed():
            sys.exit(1)
        if not check_node_dependencies(frontend_dir):
            sys.exit(1)
    
    # Start servers
    backend_process = None
    frontend_process = None
    
    try:
        print_colored("[INFO]", "=" * 60, Colors.BOLD)
        print_colored("[INFO]", "Starting RAG Agent Tool Development Servers", Colors.BOLD)
        print_colored("[INFO]", "=" * 60, Colors.BOLD)
        
        if run_backend_server:
            backend_process = run_backend(backend_host, backend_port, reload)
            time.sleep(2)  # Give backend time to start
        
        if run_frontend_server:
            frontend_process = run_frontend(frontend_dir)
            time.sleep(2)  # Give frontend time to start
        
        print_colored("[INFO]", "=" * 60, Colors.BOLD)
        print_colored("[INFO]", "Servers are running!", Colors.BOLD)
        if run_backend_server:
            print_colored("[INFO]", f"Backend:  http://{backend_host}:{backend_port}", Colors.BACKEND)
            print_colored("[INFO]", f"API Docs: http://{backend_host}:{backend_port}/docs", Colors.BACKEND)
        if run_frontend_server:
            print_colored("[INFO]", f"Frontend: Check output below for Vite URL (usually http://localhost:5173)", Colors.FRONTEND)
        print_colored("[INFO]", "Press Ctrl+C to stop all servers", Colors.INFO)
        print_colored("[INFO]", "=" * 60, Colors.BOLD)
        print()
        
        # Stream output from both processes
        import threading
        
        if backend_process:
            backend_thread = threading.Thread(
                target=stream_output,
                args=(backend_process, "[BACKEND]", Colors.BACKEND),
                daemon=True
            )
            backend_thread.start()
        
        if frontend_process:
            frontend_thread = threading.Thread(
                target=stream_output,
                args=(frontend_process, "[FRONTEND]", Colors.FRONTEND),
                daemon=True
            )
            frontend_thread.start()
        
        # Wait for processes
        while True:
            if backend_process and backend_process.poll() is not None:
                print_colored("[ERROR]", "Backend process exited unexpectedly", Colors.ERROR)
                break
            if frontend_process and frontend_process.poll() is not None:
                print_colored("[ERROR]", "Frontend process exited unexpectedly", Colors.ERROR)
                break
            time.sleep(1)
    
    except KeyboardInterrupt:
        print()
        print_colored("[INFO]", "Shutdown requested...", Colors.INFO)
    
    finally:
        # Clean up
        if backend_process:
            terminate_process(backend_process, "Backend")
        if frontend_process:
            terminate_process(frontend_process, "Frontend")
        
        print_colored("[INFO]", "All servers stopped. Goodbye!", Colors.INFO)

if __name__ == "__main__":
    main()

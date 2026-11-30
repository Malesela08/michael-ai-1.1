#!/bin/bash
# Smart dependency installer for michael-ai
# Installs packages without disturbing existing code

set -e

cd /workspaces/michael-ai-1.1
source venv/bin/activate

echo "🔧 Michael AI - Smart Dependency Installation"
echo "=============================================="
echo ""

# Configuration
TIMEOUT=120
PIP_OPTS="--default-timeout=$TIMEOUT --no-cache-dir"
RETRY_COUNT=3

# Function to install a package with retry
install_package() {
    local pkg=$1
    local retry=0
    
    echo "📦 Installing $pkg..."
    
    while [ $retry -lt $RETRY_COUNT ]; do
        if pip install $PIP_OPTS "$pkg" 2>&1 | tail -1 | grep -q "Successfully"; then
            echo "   ✓ $pkg installed"
            return 0
        fi
        retry=$((retry + 1))
        if [ $retry -lt $RETRY_COUNT ]; then
            echo "   ⏱ Retry $retry/$RETRY_COUNT..."
            sleep 5
        fi
    done
    
    echo "   ⚠ $pkg - installation deferred (network issue)"
    return 1
}

# Check already installed
echo "📋 Checking current installations..."
source venv/bin/activate && python3 -c "
import sys
packages = ['crewai', 'fastapi', 'pydantic', 'pytest', 'numpy', 'torch', 'spacy', 'requests', 'dotenv', 'mcp', 'langchain-community', 'uvicorn']
print('Currently installed:')
for pkg in packages:
    try:
        mod = __import__(pkg if pkg != 'python-dotenv' else 'dotenv')
        print(f'  ✓ {pkg}')
    except ImportError:
        print(f'  ✗ {pkg}')
"

echo ""
echo "📥 Installing critical dependencies..."
echo ""

# Priority 1: Core packages (no heavy builds)
install_package "pydantic>=2.0.0"
install_package "fastapi"
install_package "uvicorn"
install_package "mcp>=1.1.0,<2.0.0"
install_package "langchain-community"

# Priority 2: AI/ML (may take longer)
install_package "crewai[litellm]"
install_package "spacy"

# Priority 3: Heavy computation (optional, skip if network fails)
echo ""
echo "🚀 Optional heavy packages (may skip on network issues)..."
install_package "torch" || echo "   → Skipping torch (network limited)"

# Priority 4: Language models for spaCy
echo ""
echo "🌐 Downloading language models..."
python3 -m spacy download en_core_web_sm 2>&1 | tail -1

echo ""
echo "✅ Installation Complete!"
echo ""
pip list | grep -E "(crewai|fastapi|pydantic|pytest|mcp|langchain|spacy|torch|numpy|opencv|requests)"

echo ""
echo "📝 Notes:"
echo "  - All files remain unchanged"
echo "  - Use: source venv/bin/activate"
echo "  - Run tests: pytest -v"

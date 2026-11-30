#!/bin/bash
# Verification script for Michael AI setup

echo "🔍 MICHAEL AI - SETUP VERIFICATION"
echo "=================================="
echo ""

cd /workspaces/michael-ai-1.1

# Check git status
echo "📊 Git Status:"
git branch -a | head -3
git log -1 --oneline
echo ""

# Check Python environment
echo "🐍 Python Environment:"
python3 --version
echo "Virtual environment: venv/"
ls -ld venv 2>/dev/null && echo "✓ venv exists"
echo ""

# Activate and check packages
echo "📦 Package Status:"
source venv/bin/activate 2>/dev/null
pip list 2>/dev/null | grep -E "^(crewai|fastapi|pydantic|pytest|mcp|torch|spacy|numpy|requests|langchain)" || echo "⚠ Check in progress (network timeout?)"
echo ""

# Check test infrastructure
echo "🧪 Test Infrastructure:"
[ -f conftest.py ] && echo "✓ conftest.py (pytest mocks)" || echo "✗ conftest.py missing"
[ -f test_main.py ] && echo "✓ test_main.py" || echo "✗ test_main.py missing"
test_count=$(find . -name "test_*.py" | wc -l)
echo "✓ Found $test_count test files"
echo ""

# Check threat intelligence
echo "🎯 Threat Intelligence System:"
[ -f threat_intelligence.json ] && echo "✓ threat_intelligence.json" || echo "✗ missing"
[ -f THREAT_BULLETIN_SYSTEM.md ] && echo "✓ THREAT_BULLETIN_SYSTEM.md" || echo "✗ missing"
echo ""

# Check new setup files
echo "📝 Setup Documentation:"
[ -f install_deps.sh ] && echo "✓ install_deps.sh (automation)" || echo "✗ missing"
[ -f QUICK_START.md ] && echo "✓ QUICK_START.md" || echo "✗ missing"
[ -f INSTALLATION_STATUS.md ] && echo "✓ INSTALLATION_STATUS.md" || echo "✗ missing"
[ -f DEPENDENCIES_INSTALLED.txt ] && echo "✓ DEPENDENCIES_INSTALLED.txt" || echo "✗ missing"
echo ""

# Summary
echo "✅ Setup verification complete!"
echo ""
echo "To start development:"
echo "  source venv/bin/activate"
echo "  pytest -v"

set -euo pipefail
python3 scripts/audit_needs.py --work build/refs --bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar > build/audit.txt || { tail -20 build/audit.txt; exit 1; }
grep ">>>\|metadata\|unread" build/audit.txt
grep " JAR " build/audit.txt | cut -c1-300

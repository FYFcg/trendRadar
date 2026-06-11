#!/usr/bin/env python3
import yaml, os

with open('config/config.yaml', 'r', encoding='utf-8') as f:
    config_data = yaml.safe_load(f)

# Simulate _load_ai_dedup_config
dedup = config_data.get('ai_dedup', {})
print('=== AI DEDUP ===')
print(f'YAML enabled: {dedup.get("enabled")}')
print(f'YAML ai_dedup_enabled: {dedup.get("ai_dedup_enabled")}')
print(f'Loaded ENABLED would be: {dedup.get("enabled", False)}')
print(f'Loaded AI_DEDUP_ENABLED would be: {dedup.get("ai_dedup_enabled", False)}')

# Simulate _load_ai_translation_config
trans = config_data.get('ai_translation', {})
print()
print('=== AI TRANSLATION ===')
print(f'YAML enabled: {trans.get("enabled")}')
print(f'YAML language: {trans.get("language")}')
print(f'Loaded ENABLED would be: {trans.get("enabled", False)}')

# Check .env file
print()
print('=== .env CHECK ===')
env_path = '.env'
if os.path.exists(env_path):
    with open(env_path, 'r') as f:
        for line in f:
            line = line.strip()
            if 'DEDUP' in line.upper() or 'TRANSLATION' in line.upper() or 'AI_' in line.upper():
                if not line.startswith('#'):
                    print(f'  {line}')
else:
    print('No .env file')
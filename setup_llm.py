#!/usr/bin/env python3
"""
Quick setup script for LLM configurations
Helps users quickly configure their LLM providers
"""

import os
import sys


def setup_wizard():
    """Interactive setup wizard for LLM configuration"""
    print("=" * 60)
    print("Ahub LLM Configuration Setup Wizard")
    print("=" * 60)
    print()

    # Check for existing API keys
    print("Checking for existing API keys in environment...")
    print()

    api_keys = {
        "MINIMAX_API_KEY": os.environ.get("MINIMAX_API_KEY"),
        "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY"),
        "DEEPSEEK_API_KEY": os.environ.get("DEEPSEEK_API_KEY"),
        "DASHSCOPE_API_KEY": os.environ.get("DASHSCOPE_API_KEY"),
    }

    configured = []
    missing = []

    for key, value in api_keys.items():
        if value:
            print(f"✓ {key}: Configured")
            configured.append(key)
        else:
            print(f"✗ {key}: Not found")
            missing.append(key)

    print()

    if not configured:
        print("⚠️  No API keys found in environment!")
        print()
        print("Please set at least one API key:")
        print()
        print("  export MINIMAX_API_KEY='your-key'")
        print("  export OPENAI_API_KEY='sk-your-key'")
        print()
        print("Then run this script again.")
        return

    print(f"✓ Found {len(configured)} configured API key(s)")
    print()

    # Recommend default
    if "MINIMAX_API_KEY" in configured:
        recommended = "minimax"
    elif "OPENAI_API_KEY" in configured:
        recommended = "openai"
    elif "DEEPSEEK_API_KEY" in configured:
        recommended = "deepseek"
    else:
        recommended = "qwen"

    print(f"Recommended default LLM: {recommended}")
    print()

    # Ask if user wants to set default
    response = input(f"Set {recommended} as default? (Y/n): ").strip().lower()

    if response in ['', 'y', 'yes']:
        from ahub.llm_config import get_llm_config_manager
        manager = get_llm_config_manager()
        manager.set_default(recommended)
        print(f"✓ Set {recommended} as default")
    else:
        print("Skipped setting default")

    print()
    print("=" * 60)
    print("Setup Complete!")
    print("=" * 60)
    print()
    print("Next steps:")
    print("  1. View configurations: python llm_config_cli.py list")
    print("  2. Test configuration: python llm_config_cli.py test")
    print("  3. Start Ahub: python -m ahub.server")
    print()


def quick_test():
    """Quick test of LLM configurations"""
    print("Testing LLM configurations...")
    print()

    from ahub.llm_config import get_llm_config_manager

    manager = get_llm_config_manager()
    configs = manager.configs

    if not configs:
        print("❌ No configurations found")
        return

    for name, config in configs.items():
        status = "✓" if config.api_key else "✗"
        default = " [DEFAULT]" if config.default else ""
        print(f"{status} {name}{default}: {config.model}")

    print()
    print(f"Total: {len(configs)} configurations")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        quick_test()
    else:
        setup_wizard()


if __name__ == '__main__':
    main()

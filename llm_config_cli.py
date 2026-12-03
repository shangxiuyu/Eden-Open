#!/usr/bin/env python3
"""
LLM Configuration Management CLI
Manage LLM provider configurations for Ahub agents
"""

import sys
import argparse
from ahub.llm_config import get_llm_config_manager


def list_configs():
    """List all LLM configurations"""
    manager = get_llm_config_manager()
    configs = manager.configs

    if not configs:
        print("No LLM configurations found.")
        return

    print("\n=== Available LLM Configurations ===\n")
    for name, config in configs.items():
        default_marker = " [DEFAULT]" if config.default else ""
        print(f"📦 {name}{default_marker}")
        print(f"   Provider: {config.provider}")
        print(f"   Model: {config.model}")
        print(f"   Base URL: {config.base_url or 'N/A'}")
        print(f"   API Key: {'✓ Configured' if config.api_key else '✗ Missing'}")
        if config.description:
            print(f"   Description: {config.description}")
        print()


def show_config(name: str):
    """Show details of a specific configuration"""
    manager = get_llm_config_manager()
    config = manager.get_config(name)

    if not config:
        print(f"❌ Configuration '{name}' not found")
        return

    print(f"\n=== Configuration: {name} ===\n")
    print(f"Provider: {config.provider}")
    print(f"Model: {config.model}")
    print(f"Base URL: {config.base_url or 'N/A'}")
    print(f"API Key: {'✓ Configured' if config.api_key else '✗ Missing'}")
    print(f"Default: {'Yes' if config.default else 'No'}")
    if config.description:
        print(f"Description: {config.description}")
    print()


def add_config(name: str, provider: str, model: str, api_key_env: str,
               base_url: str = None, description: str = None, set_default: bool = False):
    """Add a new LLM configuration"""
    manager = get_llm_config_manager()

    config = {
        "provider": provider,
        "model": model,
        "api_key_env": api_key_env,
        "base_url": base_url,
        "default": set_default,
        "description": description or f"{provider} - {model}"
    }

    manager.add_config(name, config)
    print(f"✓ Added configuration: {name}")

    if set_default:
        manager.set_default(name)
        print(f"✓ Set as default: {name}")


def remove_config(name: str):
    """Remove an LLM configuration"""
    manager = get_llm_config_manager()

    if name not in manager.configs:
        print(f"❌ Configuration '{name}' not found")
        return

    confirm = input(f"Are you sure you want to remove '{name}'? (y/N): ")
    if confirm.lower() != 'y':
        print("Cancelled")
        return

    manager.remove_config(name)
    print(f"✓ Removed configuration: {name}")


def set_default(name: str):
    """Set a configuration as default"""
    manager = get_llm_config_manager()

    try:
        manager.set_default(name)
        print(f"✓ Set default: {name}")
    except ValueError as e:
        print(f"❌ {e}")


def test_config(name: str = None):
    """Test an LLM configuration"""
    manager = get_llm_config_manager()
    config = manager.get_config(name)

    if not config:
        print(f"❌ Configuration '{name or 'default'}' not found")
        return

    print(f"\n=== Testing Configuration: {config.name} ===\n")
    print(f"Provider: {config.provider}")
    print(f"Model: {config.model}")
    print(f"Base URL: {config.base_url or 'N/A'}")

    if not config.api_key:
        print("❌ API Key not configured")
        return

    print("✓ API Key configured")
    print("\nConfiguration looks good! ✓")


def main():
    parser = argparse.ArgumentParser(
        description="Manage LLM configurations for Ahub agents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # List all configurations
  python llm_config_cli.py list

  # Show specific configuration
  python llm_config_cli.py show minimax

  # Add new configuration
  python llm_config_cli.py add deepseek \\
    --provider openai \\
    --model deepseek-chat \\
    --api-key-env DEEPSEEK_API_KEY \\
    --base-url https://api.deepseek.com/v1 \\
    --description "DeepSeek AI"

  # Set default configuration
  python llm_config_cli.py set-default minimax

  # Remove configuration
  python llm_config_cli.py remove deepseek

  # Test configuration
  python llm_config_cli.py test minimax
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Command to execute')

    # List command
    subparsers.add_parser('list', help='List all LLM configurations')

    # Show command
    show_parser = subparsers.add_parser('show', help='Show details of a configuration')
    show_parser.add_argument('name', help='Configuration name')

    # Add command
    add_parser = subparsers.add_parser('add', help='Add a new LLM configuration')
    add_parser.add_argument('name', help='Configuration name')
    add_parser.add_argument('--provider', required=True, help='Provider type (openai, minimax, etc.)')
    add_parser.add_argument('--model', required=True, help='Model name')
    add_parser.add_argument('--api-key-env', required=True, help='Environment variable for API key')
    add_parser.add_argument('--base-url', help='Base URL for API')
    add_parser.add_argument('--description', help='Description of the configuration')
    add_parser.add_argument('--set-default', action='store_true', help='Set as default configuration')

    # Remove command
    remove_parser = subparsers.add_parser('remove', help='Remove an LLM configuration')
    remove_parser.add_argument('name', help='Configuration name')

    # Set-default command
    default_parser = subparsers.add_parser('set-default', help='Set a configuration as default')
    default_parser.add_argument('name', help='Configuration name')

    # Test command
    test_parser = subparsers.add_parser('test', help='Test an LLM configuration')
    test_parser.add_argument('name', nargs='?', help='Configuration name (default if not specified)')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    # Execute command
    if args.command == 'list':
        list_configs()
    elif args.command == 'show':
        show_config(args.name)
    elif args.command == 'add':
        add_config(
            args.name,
            args.provider,
            args.model,
            args.api_key_env,
            args.base_url,
            args.description,
            args.set_default
        )
    elif args.command == 'remove':
        remove_config(args.name)
    elif args.command == 'set-default':
        set_default(args.name)
    elif args.command == 'test':
        test_config(args.name)


if __name__ == '__main__':
    main()

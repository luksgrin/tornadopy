import os
import json
from web3 import Web3
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

def parse_local_deployments():
    """Parse local deployments from broadcast directory"""
    # Define the base directory path
    base_dir = Path(__file__).parent.parent.parent / 'broadcast' / 'Deploy.s.sol'

    # Object to store the parsed JSON data for each subdirectory
    results = {
        'deployments': {}
    }

    # Read all entries in the base directory
    if not base_dir.exists():
        return results
    
    # Process each entry that is a directory
    for subdir in base_dir.iterdir():
        if subdir.is_dir():
            subdir_name = subdir.name
            file_path = subdir / 'run-latest.json'
            
            # Check if the file exists before attempting to read it
            if file_path.exists():
                try:
                    results['deployments'][f'netId{subdir_name}'] = {}
                    
                    with open(file_path, 'r') as f:
                        broadcast_data = json.load(f)
                    
                    create_transactions = [
                        tx for tx in broadcast_data['transactions']
                        if tx['transactionType'] == 'CREATE'
                    ]
                    
                    for transaction in create_transactions:
                        contract_name = transaction['contractName']
                        contract_name = contract_name if contract_name else 'MiMCSponge'
                        contract_address = Web3.to_checksum_address(transaction['contractAddress'])
                        
                        if contract_name in ['Verifier', 'MiMCSponge']:
                            results['deployments'][f'netId{subdir_name}'][contract_name] = contract_address
                        elif contract_name == 'ETHTornado':
                            if 'eth' not in results['deployments'][f'netId{subdir_name}']:
                                results['deployments'][f'netId{subdir_name}']['eth'] = {
                                    'instanceAddress': {},
                                    'symbol': 'ETH',
                                    'decimals': 18
                                }
                            
                            # Convert amount from wei to eth
                            amount = float(transaction['arguments'][2]) / 1e18
                            results['deployments'][f'netId{subdir_name}']['eth']['instanceAddress'][str(amount)] = contract_address
                        else:
                            # Handle ERC20 tokens
                            erc20_address = transaction['arguments'][4].lower()
                            
                            if erc20_address not in results['deployments'][f'netId{subdir_name}']:
                                results['deployments'][f'netId{subdir_name}'][erc20_address] = {
                                    'instanceAddress': {}
                                }
                            
                            amount = transaction['arguments'][2]
                            results['deployments'][f'netId{subdir_name}'][erc20_address]['instanceAddress'][str(amount)] = contract_address
                            
                except Exception as e:
                    print(f"Error reading or parsing file in {subdir_name}: {e}")
            else:
                print(f"File not found: {file_path}")
    
    return results

def get_config(net_id):
    """Get configuration for the specified network ID"""
    # First try to get local deployments
    local_config = parse_local_deployments()
    if f'netId{net_id}' in local_config['deployments']:
        return local_config['deployments'][f'netId{net_id}']
    
    # If no local deployment found, return the hardcoded config
    config = {
        'netId1': {
            'eth': {
                'instanceAddress': {
                    '0.1': '0x12D66f87A04A9E220743712cE6d9bB1B5616B8Fc',
                    '1': '0x47CE0C6eD5B0Ce3d3A51fdb1C52DC66a7c3c2936',
                    '10': '0x910Cbd523D972eb0a6f4cAe4618aD62622b39DbF',
                    '100': '0xA160cdAB225685dA1d56aa342Ad8841c3b53f291',
                },
                'symbol': 'ETH',
                'decimals': 18,
            },
            # Add other token configurations as needed
        },
        'netId42': {
            'eth': {
                'instanceAddress': {
                    '0.1': '0x8b3f5393bA08c24cc7ff5A66a832562aAB7bC95f',
                    '1': '0xD6a6AC46d02253c938B96D12BE439F570227aE8E',
                    '10': '0xe1BE96331391E519471100c3c1528B66B8F4e5a7',
                    '100': '0xd037E0Ac98Dab2fCb7E296c69C6e52767Ae5414D',
                },
                'symbol': 'ETH',
                'decimals': 18,
            },
            # Add other token configurations as needed
        }
    }
    
    return config.get(f'netId{net_id}', {})
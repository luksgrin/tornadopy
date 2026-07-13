#pragma version ^0.4.3

@external
@payable
def __default__():
    raise "this contract does not accept ETH"
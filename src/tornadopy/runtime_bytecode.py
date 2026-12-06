import boa
import json

class RuntimeBytecodeHandler:
    name: str = "RuntimeBytecodeDeployedContract"
    def __init__(self, runtime_bytecode_path: str, interface_path: str | None = None):
        # `interface_path` (optional) is a Vyper interface file (`.vyi`) describing the deployed
        # contract's ABI. When given, `deploy()` returns a boa ABIContract bound at the address
        # (so its methods are callable) instead of a raw Address.
        self.interface_path = interface_path
        self.runtime_bytecode = self.load_runtime_bytecode(runtime_bytecode_path)
        self.creation_bytecode = self.creation_bytecode_from_runtime_bytecode(self.runtime_bytecode)

    def load_runtime_bytecode(self, path: str) -> bytes:
        with open(path, "r") as f:
            data = json.load(f)
        if "runtimeBytecode" not in data:
            raise ValueError(f"Invalid runtime bytecode JSON file: {path}")
        if "contractName" in data:
            self.name = data["contractName"]
        if data["runtimeBytecode"].startswith("0x"):
            return bytes.fromhex(data["runtimeBytecode"][2:])
        else:
            return bytes.fromhex(data["runtimeBytecode"])
        
    @staticmethod
    def creation_bytecode_from_runtime_bytecode(runtime_bytecode: bytes) -> bytes:
        """Wrap constructor-arg-free runtime bytecode in minimal init code that RETURNs it."""
        size = len(runtime_bytecode)
        assert size <= 0x6000, "Runtime bytecode is larger than 24576 bytes"

        if size > 0xFF:                                    # 2-byte size -> PUSH2, code starts at 0x12
            push_size = b"\x61" + size.to_bytes(2, "big")  # PUSH2 <size>
            code_start = b"\x12"
        else:                                              # 1-byte size -> PUSH1, code starts at 0x11
            push_size = b"\x60" + size.to_bytes(1, "big")  # PUSH1 <size>
            code_start = b"\x11"
        return (
            bytes.fromhex("6080604052")   # PUSH1 0x80  PUSH1 0x40  MSTORE
            + push_size                    # PUSH1/PUSH2 <size>
            + b"\x80"                      # DUP1
            + b"\x60" + code_start         # PUSH1 <code_start>   (offset where runtime code begins)
            + b"\x60\x00\x39"              # PUSH1 0x00  CODECOPY  (mem[0:size] = initcode[code_start:])
            + b"\x60\x00\xf3"              # PUSH1 0x00  RETURN    (return mem[0:size] as deployed code)
            + b"\xfe"                      # INVALID  (padding so runtime code sits exactly at code_start)
            + runtime_bytecode
        )

    def deploy(self, value: int = 0):
        # NOTE: boa's local Env.deploy_code forwards to deploy(sender, gas, value, bytecode, ...),
        # so `bytecode` MUST be passed by keyword (the first positional is `sender`).
        address, _ = boa.env.deploy_code(
            bytecode=self.creation_bytecode,
            value=value
        )
        # With an interface, hand back an interfaceable ABIContract; otherwise the raw Address.
        if self.interface_path is not None:
            return boa.load_vyi(self.interface_path, name=self.name).at(address)
        return address


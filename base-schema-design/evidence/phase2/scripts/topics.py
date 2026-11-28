from keccak import topic
T={}
def add(name,sig): T[name]=topic(sig)
add("erc20_transfer","Transfer(address,address,uint256)")
add("v2_swap","Swap(address,uint256,uint256,uint256,uint256,address)")
add("v2_sync","Sync(uint112,uint112)")
add("v2_paircreated","PairCreated(address,address,address,uint256)")
add("v3_swap","Swap(address,address,int256,int256,uint160,uint128,int24)")
add("v3_poolcreated","PoolCreated(address,address,uint24,int24,address)")
add("v3_mint","Mint(address,address,int24,int24,uint128,uint256,uint256)")
add("v3_burn","Burn(address,int24,int24,uint128,uint256,uint256)")
add("v4_swap","Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
add("v4_initialize","Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)")
add("v4_modifyliq","ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
add("aero_swap","Swap(address,address,uint256,uint256,uint256,uint256)")
add("aero_sync","Sync(uint256,uint256)")
add("aero_poolcreated","PoolCreated(address,address,bool,address,uint256)")
add("slip_poolcreated","PoolCreated(address,address,int24,address)")
add("weth_deposit","Deposit(address,uint256)")
add("weth_withdrawal","Withdrawal(address,uint256)")
add("erc20_approval","Approval(address,address,uint256)")
add("transfer_single","TransferSingle(address,address,address,uint256,uint256)")
add("transfer_batch","TransferBatch(address,address,address,uint256[],uint256[])")
add("zora_coincreated_v4","CoinCreatedV4(address,address,address,address,string,string,string,address,(address,address,uint24,int24,address),bytes32,string)")
add("zora_creatorcoin_created","CreatorCoinCreated(address,address,address,address,string,string,string,address,(address,address,uint24,int24,address),bytes32,string)")
add("zora_swapped","Swapped(address,address,bool,(address,address,uint24,int24,address),bytes32,(bool,int256,uint160),int128,int128,bool,bytes,uint160)")
add("clanker_v4_tokencreated","TokenCreated(address,address,address,string,string,string,string,string,int24,address,bytes32,address,address,address,uint256,address[])")
add("rwa_launched","Launched(address,bytes32,address,address,uint256,int24)")
add("rwa_trade","Trade(bytes32,address,address,address,uint256,bytes32)")
add("doppler_create","Create(address,address,address,address)")
NAME={v:k for k,v in T.items()}
if __name__=="__main__":
    # checks against values seen in the repo and public knowledge
    assert T["v2_swap"]=="0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
    assert T["v2_sync"]=="0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
    assert T["v4_swap"]=="0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
    assert T["clanker_v4_tokencreated"]=="0x9299d1d1a88d8e1abdc591ae7a167a6bc63a8f17d695804e9091ee33aa89fb67"
    assert T["doppler_create"]=="0x68ff1cfcdcf76864161555fc0de1878d8f83ec6949bf351df74d8a4a1a2679ab"
    for k,v in T.items(): print(k,v)

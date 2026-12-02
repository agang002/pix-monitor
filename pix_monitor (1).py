from web3 import Web3
import requests
import time
from datetime import datetime

# ==================== 配置区域 ====================
MAIN_RPC = "https://api.blockvectra.com/v1/polygon_mainnet/rgw_5049638aad7fab938222745c1eb8f28d3810f73517be95899af36cdfbb2ad79f"
FALLBACK_RPC_LIST = [
    "https://rpc.nodeflare.app/polygon/v1/nf_live_1014fe349e1ba7aabed42642acb6b49827567d93a6a50048bc3d7e32dec50c4d",
    "https://polygon.publicnode.com",
    "https://1rpc.io/matic",
    "https://tenderly.rpc.polygon.community"
]

TOKEN_ADDRESS = "0xab787774bdf01fc22410165ffabf76e0e0ebc94f"
PAIR_ADDRESS = "0x1011e6d2982EB5677CC8a59EeE6E23492dbF37B7"

DINGTALK_WEBHOOK = "https://oapi.dingtalk.com/robot/send?access_token=21d2e2fe08a91f30e30174107c46727f41bcf1b61255453e0cbf5f61215d128f"

MIN_VALUE_CNY = 500
POLL_INTERVAL = 10
MAX_BLOCK_RANGE = 10
# ==================================================

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

current_rpc_index = 0
all_rpc_pool = [MAIN_RPC] + FALLBACK_RPC_LIST
w3 = None


def reconnect_web3():
    global w3, current_rpc_index
    total = len(all_rpc_pool)
    for i in range(total):
        idx = (current_rpc_index + i) % total
        rpc_url = all_rpc_pool[idx]
        try:
            print(f"尝试连接RPC：{rpc_url[:80]}...")
            tmp_w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 25}))
            if tmp_w3.is_connected():
                w3 = tmp_w3
                current_rpc_index = idx
                print(f"RPC连接成功 ✔")
                return True
        except Exception as e:
            print(f"RPC连接失败：{e}")
    print("全部RPC节点均无法连接，等待10秒重试")
    time.sleep(10)
    return False


def get_pix_price_usd():
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{TOKEN_ADDRESS}"
        resp = requests.get(url, timeout=8)
        data = resp.json()
        if data.get("pairs"):
            pair = max(data["pairs"], key=lambda x: float(x.get("liquidity", {}).get("usd", 0) or 0))
            return float(pair["priceUsd"])
    except Exception as e:
        print(f"获取价格异常: {e}")
    return 0


def send_dingtalk(content):
    payload = {"msgtype": "text", "text": {"content": content}}
    try:
        r = requests.post(DINGTALK_WEBHOOK, json=payload, timeout=10)
        print(f"[{datetime.now().strftime('%H:%M:%S')}] 钉钉返回：{r.status_code}")
    except Exception as e:
        print(f"钉钉推送失败：{e}")


def fetch_logs_split(from_blk, to_blk):
    all_logs = []
    start = from_blk
    while start <= to_blk:
        end = min(start + MAX_BLOCK_RANGE - 1, to_blk)
        logs = w3.eth.get_logs({
            "fromBlock": start,
            "toBlock": end,
            "address": Web3.to_checksum_address(TOKEN_ADDRESS),
            "topics": [
                TRANSFER_TOPIC,
                None,
                Web3.to_hex(b"\x00" * 12 + bytes.fromhex(PAIR_ADDRESS[2:]))
            ]
        })
        all_logs.extend(logs)
        start = end + 1
    return all_logs


def main():
    print("PiX 卖出监控启动（阈值：500元）")
    send_dingtalk("卖出监控已启动，条件：卖出金额 ≥500元推送提醒")

    while not reconnect_web3():
        pass

    last_block = w3.eth.block_number - 3
    last_price = 0
    last_price_time = 0

    while True:
        try:
            current_block = w3.eth.block_number
            if current_block > last_block:
                logs = fetch_logs_split(last_block + 1, current_block)
                for log in logs:
                    amount = int(log["data"].hex(), 16) / 10**18
                    now_ts = time.time()
                    if now_ts - last_price_time > 30 or last_price == 0:
                        last_price = get_pix_price_usd()
                        last_price_time = now_ts
                        print(f"当前价格：${last_price:.6f}")
                    value_usd = amount * last_price
                    value_cny = value_usd * 7.2
                    if value_cny < MIN_VALUE_CNY:
                        print(f"忽略小额卖出：{amount:.2f} PiX，约 {value_cny:.0f} 元")
                        continue
                    tx_hash = log["transactionHash"].hex()
                    seller = "0x" + log["topics"][1].hex()[-40:]
                    msg = (
                        f"【卖出提醒】\n"
                        f"数量：{amount:.2f} PiX\n"
                        f"折合：{value_cny:.0f} 元\n"
                        f"卖出地址：{seller}\n"
                        f"交易：https://polygonscan.com/tx/{tx_hash}\n"
                        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                    )
                    print(msg)
                    send_dingtalk(msg)
                last_block = current_block
                print(f"[{datetime.now().strftime('%H:%M:%S')}] 扫描至区块 {current_block}")
        except Exception as e:
            print(f"异常，尝试切换RPC：{e}")
            reconnect_web3()
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
# 在 Oracle Cloud Free Tier 上跑網站偵察

目的：讓 Oracle 的免費雲端主機自動去 Vacations To Go 和 CruiseDirect 看一輪，
把網頁與價格 JSON 存成 `recon_output.zip`，用來完成兩個網站的爬蟲。

## 1. 建立免費主機（約 10 分鐘，只做一次）

1. 到 Oracle Cloud 註冊 Free Tier。
   - **Home Region** 註冊後不能改，建議選 **Japan East (Tokyo)**、**Japan Central (Osaka)** 或 **Singapore**。
2. 主控台 → **Compute → Instances → Create instance**：
   - **Image**：Canonical Ubuntu 24.04
   - **Shape**：`VM.Standard.A1.Flex`（Ampere ARM），2 OCPU / 12 GB 就夠，仍在永久免費額度內。
     - 若出現 *Out of capacity*，可以換一個 Availability Domain 或晚點再試。
     - 也可以改用 `VM.Standard.E2.1.Micro`（1 GB），腳本會自動加 swap，只是慢一些。
   - **Networking**：保留預設（自動配公用 IP）。
   - **SSH keys**：選 *Generate a key pair*，把 **private key 下載保存好**。
3. 建立完成後，在 instance 頁面記下 **Public IP address**。

## 2. 連上主機並執行一行指令

在自己的電腦（Mac 用「終端機」，Windows 用 PowerShell）：

```bash
ssh -i <下載的私鑰檔> ubuntu@<Public IP>
```

> Mac 若提示私鑰權限太開放，先執行 `chmod 600 <私鑰檔>`。

連上之後貼上這一行：

```bash
curl -fsSL https://raw.githubusercontent.com/singwillychen/Finding-good-bargain-cruise/claude/peaceful-fermat-hcartv/scripts/oracle_setup.sh | bash
```

腳本會自動完成以下步驟：

1. 安裝 Python、Chromium。
2. 下載本專案。
3. 自動偵察兩個網站：
   - 只跟亞洲相關的連結，每站最多 25 頁；
   - 每頁之間停 3–6 秒；
   - **不登入**。

全部約 10–15 分鐘。

## 3. 把結果抓回來

**另開一個**自己電腦上的終端機（不是在 Oracle 主機裡）：

```bash
scp -i <私鑰檔> ubuntu@<Public IP>:cruise/recon_output.zip .
```

然後把 `recon_output.zip` 傳到對話裡。

## 可能遇到的狀況

- **最後顯示「N 頁看起來被網站擋下」**：郵輪網站常會擋雲端機房的 IP。這時改用方案 A，在自己電腦上跑 `python scripts/recon.py`（有視窗、可手動操作）。
- **VTG 的 90-Day Ticker**：需要登入，自動模式不會碰帳號，這部分之後在自己電腦上補。帳密只放在主機的 `.env`，不要貼到對話裡。
- **之後要長期運作**：A1 主機同樣是 ARM64，和 QNAP TS-932X 相同，`docker compose up -d` 可以直接在 Oracle 上跑整個網站（README 的部署步驟一樣適用）。
  - 若要從外面連到網頁，需要在 VCN 的 Security List 開 8000 埠。建議只開給自己的 IP。

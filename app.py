
import streamlit as st
import pandas as pd
import numpy as np
import io
import math
import matplotlib.pyplot as plt

# ------------------ Styling ------------------
st.set_page_config(page_title="ESS Battery Life Estimator", layout="wide")
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;600;700&display=swap');
    html, body, [class*="css"]  {
        font-family: 'Noto Sans JP', sans-serif;
    }
    .metric-card {
        padding: 12px 16px; border-radius: 16px; box-shadow: 0 1px 6px rgba(0,0,0,.08);
        background: white; margin-bottom: 8px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ------------------ Core models (same as minimal toolkit) ------------------
def arrhenius_factor(T_c: float, T_ref_c: float = 25.0, Ea_eV: float = 0.5) -> float:
    k = 8.617333262145e-5  # eV/K
    T = T_c + 273.15
    T_ref = T_ref_c + 273.15
    return math.exp((Ea_eV/k) * (1.0/T - 1.0/T_ref))

def calendar_fade(months: float, T_c: float = 25.0, SOC_ref: float = 0.5, k_cal_25C_50SOC_per_sqrt_month: float = 0.35):
    soc_factor = 0.7 + 0.6 * SOC_ref
    temp_factor = arrhenius_factor(T_c, 25.0, Ea_eV=0.5)
    return k_cal_25C_50SOC_per_sqrt_month * soc_factor * temp_factor * math.sqrt(max(months, 0.0))

def turning_points(series: np.ndarray) -> np.ndarray:
    x = np.asarray(series, dtype=float)
    x = x[np.insert(np.diff(x) != 0, 0, True)]
    if len(x) < 3:
        return x
    tp = [x[0]]
    for i in range(1, len(x)-1):
        if (x[i] > x[i-1] and x[i] > x[i+1]) or (x[i] < x[i-1] and x[i] < x[i+1]):
            tp.append(x[i])
    tp.append(x[-1])
    return np.array(tp)

def rainflow_SOC_cycles(soc_series: np.ndarray):
    tp = turning_points(soc_series)
    stack = []
    results = []
    for y in tp:
        stack.append(y)
        while len(stack) >= 3:
            x1, x2, x3 = stack[-3], stack[-2], stack[-1]
            r1 = abs(x2 - x1)
            r2 = abs(x3 - x2)
            if r2 < r1:
                break
            DoD = r1
            mean = (x1 + x2) / 2.0
            results.append((DoD, mean))
            stack.pop(-2)
    for i in range(len(stack)-1):
        DoD = abs(stack[i+1] - stack[i])
        mean = (stack[i+1] + stack[i]) / 2.0
        results.append((DoD, mean))
    return results

def wohler_cycle_life_DoD(DoD: float, chem: str = "LFP") -> float:
    DoD = max(min(DoD, 1.0), 1e-6)
    if chem.upper() == "LFP":
        a, b = 7000.0, 0.65
    else:
        a, b = 5000.0, 0.80
    return a * (DoD ** (-b))

def cycle_damage_per_event(DoD: float, T_c: float = 25.0, Cr: float = 0.5, chem: str = "LFP") -> float:
    N_ref = wohler_cycle_life_DoD(DoD, chem=chem)
    temp_mult = arrhenius_factor(T_c, 25.0, Ea_eV=0.25)
    rate_mult = 1.0 + 0.6 * max(Cr - 0.5, 0.0)
    N_effective = max(N_ref / (temp_mult * rate_mult), 1.0)
    return 1.0 / N_effective

def estimate_life_from_profile(
    df: pd.DataFrame,
    soc_col: str = "soc_frac",
    temp_col: str = "temp_c",
    power_col: str = "power_kw",
    capacity_kwh: float = None,
    chem: str = "LFP",
    default_temp_c: float = 25.0,
    ref_c_rate: float = 0.5,
    calendar_soc_ref: float = 0.5,
    min_dod_for_count: float = 0.0,
):
    if soc_col not in df.columns:
        raise ValueError(f"Missing column '{soc_col}'.")

    soc = df[soc_col].astype(float).to_numpy()
    half_cycles_raw = rainflow_SOC_cycles(soc)
    # Optional DoD thresholding to suppress chatter
    half_cycles = [(d, m) for (d, m) in half_cycles_raw if d >= min_dod_for_count]

    temps = df[temp_col].astype(float).to_numpy() if (temp_col in df.columns) else None
    powers = df[power_col].astype(float).to_numpy() if (power_col in df.columns) else None

    if powers is not None and capacity_kwh:
        inst_cr = np.clip(np.abs(powers) / max(capacity_kwh, 1e-6), 0, None)
        avg_cr = float(np.nanmean(inst_cr))
    else:
        avg_cr = ref_c_rate

    if isinstance(df.index, pd.DatetimeIndex):
        avg_temp = float(np.nanmean(temps)) if temps is not None else default_temp_c
        total_days = (df.index.max() - df.index.min()).total_seconds() / 86400.0
    else:
        avg_temp = default_temp_c
        total_days = len(df) / (60.0 * 24.0)

    cycle_damage = 0.0
    cycle_summary = []
    for DoD, mean_soc in half_cycles:
        dod_frac = min(max(DoD, 0.0), 1.0)
        d = cycle_damage_per_event(dod_frac, T_c=avg_temp, Cr=avg_cr, chem=chem)
        cycle_damage += d
        cycle_summary.append({"DoD_frac": float(dod_frac), "mean_soc": float(mean_soc), "damage": float(d)})

    months = (total_days / 30.437)
    cal_fade_pct = calendar_fade(months, T_c=avg_temp, SOC_ref=calendar_soc_ref)
    EOL_LOSS_PCT = 20.0
    calendar_damage = cal_fade_pct / EOL_LOSS_PCT

    total_damage = cycle_damage + calendar_damage
    remaining_life_fraction = max(0.0, 1.0 - total_damage)
    EFC = sum([c["DoD_frac"] for c in cycle_summary]) / 2.0

    return {
        "avg_temperature_c": avg_temp,
        "avg_c_rate": avg_cr,
        "duration_days": total_days,
        "calendar_fade_pct": cal_fade_pct,
        "calendar_damage": calendar_damage,
        "cycle_damage": cycle_damage,
        "life_fraction_used": total_damage,
        "remaining_life_fraction": remaining_life_fraction,
        "equivalent_full_cycles": EFC,
        "cycle_detail": cycle_summary,
    }

# ------------------ UI ------------------
st.title("ESS Battery Life Estimator")

st.sidebar.header("1) データの読み込み")
uploaded = st.sidebar.file_uploader("CSVファイルをアップロード", type=["csv"])
time_col = st.sidebar.text_input("時刻列名（空ならインデックス扱い）", value="timestamp")
soc_col = st.sidebar.text_input("SOC列名（0..1）", value="soc_frac")
temp_col = st.sidebar.text_input("温度列名（℃）", value="temp_c")
power_col = st.sidebar.text_input("出力列名（kW）", value="power_kw")

st.sidebar.header("2) パラメータ")
capacity_kwh = st.sidebar.number_input("容量 [kWh]", min_value=0.0, value=1000.0, step=10.0)
chem = st.sidebar.selectbox("化学系", ["LFP", "NMC/NCA"])
calendar_soc_ref = st.sidebar.slider("カレンダーSOC参照値", 0.0, 1.0, 0.5, step=0.05)
ref_c_rate = st.sidebar.number_input("基準Cレート（出力列なしの場合）", min_value=0.0, value=0.5, step=0.1)
min_dod = st.sidebar.slider("計上する最小DoD（チャタリング抑制）", 0.0, 0.3, 0.01, step=0.01)

if uploaded is not None:
    df = pd.read_csv(uploaded)
    if time_col in df.columns:
        df[time_col] = pd.to_datetime(df[time_col], errors="coerce")
        df = df.dropna(subset=[time_col]).set_index(time_col).sort_index()
    st.subheader("先頭プレビュー")
    st.dataframe(df.head(20))

    with st.spinner("寿命を推定中..."):
        res = estimate_life_from_profile(
            df,
            soc_col=soc_col,
            temp_col=temp_col if temp_col in df.columns else "temp_c",
            power_col=power_col if power_col in df.columns else "power_kw",
            capacity_kwh=capacity_kwh if power_col in df.columns else None,
            chem=chem,
            ref_c_rate=ref_c_rate,
            calendar_soc_ref=calendar_soc_ref,
            min_dod_for_count=min_dod,
        )

    # ---- Metrics ----
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("寿命消耗率", f"{res['life_fraction_used']:.3f}")
    with c2:
        st.metric("残寿命（比率）", f"{res['remaining_life_fraction']:.3f}")
    with c3:
        st.metric("EFC（相当フルサイクル）", f"{res['equivalent_full_cycles']:.1f}")
    with c4:
        st.metric("カレンダー劣化 [%]", f"{res['calendar_fade_pct']:.2f}")

    # ---- Charts ----
    st.subheader("SOC 時系列（先頭一部）")
    if soc_col in df.columns:
        fig1, ax1 = plt.subplots()
        df[soc_col].iloc[: min(5000, len(df))].plot(ax=ax1)
        ax1.set_xlabel("time")
        ax1.set_ylabel("SOC (fraction)")
        st.pyplot(fig1)

    # DoD histogram
    st.subheader("DoD（半サイクル）ヒストグラム")
    dods = [c["DoD_frac"] for c in res["cycle_detail"]]
    if len(dods) > 0:
        fig2, ax2 = plt.subplots()
        ax2.hist(dods, bins=30)
        ax2.set_xlabel("DoD (fraction)")
        ax2.set_ylabel("count")
        st.pyplot(fig2)

    # Damage contribution by DoD
    st.subheader("DoD別 損耗寄与（棒）")
    if len(dods) > 0:
        df_contrib = pd.DataFrame(res["cycle_detail"])
        df_contrib["DoD_bin"] = pd.cut(df_contrib["DoD_frac"], bins=np.linspace(0, 1, 21), include_lowest=True)
        agg = df_contrib.groupby("DoD_bin")["damage"].sum().reset_index()
        fig3, ax3 = plt.subplots()
        ax3.bar(agg["DoD_bin"].astype(str), agg["damage"])
        ax3.set_xlabel("DoD bin")
        ax3.set_ylabel("damage sum")
        plt.xticks(rotation=90)
        st.pyplot(fig3)

    # ---- Raw table ----
    st.subheader("半サイクル詳細（上位1,000件）")
    st.dataframe(pd.DataFrame(res["cycle_detail"]).head(1000))

    # ---- Download result ----
    st.subheader("結果のダウンロード")
    st.download_button(
        label="結果JSONをダウンロード",
        data=io.BytesIO(bytes(__import__("json").dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")),
        file_name="life_estimation_result.json",
        mime="application/json",
    )
else:
    st.info("左のサイドバーからCSVをアップロードしてください。サンプルCSVでも試せます。")

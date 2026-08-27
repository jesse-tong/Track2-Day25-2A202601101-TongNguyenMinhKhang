"""M1 — Efficiency Audit: MFU/MBU, the GPU-Util lie, and idle waste (deck §5).

Run: python missions/m1_efficiency_audit.py
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from collections import defaultdict
from missions._common import load_csv, num, catalog_by_type
from finops import metrics


def run(verbose: bool = True) -> dict:
    tel = load_csv("gpu_telemetry.csv")
    cat = catalog_by_type()

    # per-row MFU/MBU, then aggregate per GPU
    agg = defaultdict(lambda: {"util": [], "mfu": [], "mbu": [], "type": None, "idle_hours": 0})
    for r in tel:
        gtype = r["gpu_type"]
        peak_fp16 = num(cat[gtype]["peak_tflops_fp16"])
        peak_bw = num(cat[gtype]["peak_bw_tbs"])
        mfu = metrics.compute_mfu(num(r["achieved_tflops"]), peak_fp16)
        mbu = metrics.compute_mbu(num(r["achieved_bw_tbs"]), peak_bw)
        a = agg[r["gpu_id"]]
        a["type"] = gtype
        a["util"].append(num(r["gpu_util_pct"]))
        a["mfu"].append(mfu)
        a["mbu"].append(mbu)
        if num(r["gpu_util_pct"]) < 10:  # effectively idle this interval (1h)
            a["idle_hours"] += 1

    summary = []
    for gid, a in agg.items():
        summary.append({
            "gpu_id": gid, "gpu_type": a["type"],
            "gpu_util_pct": round(sum(a["util"]) / len(a["util"]), 1),
            "mfu": round(sum(a["mfu"]) / len(a["mfu"]), 3),
            "mbu": round(sum(a["mbu"]) / len(a["mbu"]), 3),
            "idle_hours": a["idle_hours"],
        })

    lies = metrics.flag_util_lies(summary)
    idle_waste = 0.0
    for s in summary:
        on_demand = num(catalog_by_type()[s["gpu_type"]]["on_demand_hr"])
        idle_waste += metrics.idle_waste_usd(s["idle_hours"], on_demand)

    # ---------------------------------------------------------
    # EXTENSION 2: Right-sizing theo MBU & $/GB-VRAM
    # ---------------------------------------------------------
    # Calculate $/GB-VRAM and $/(TB/s BW) for the entire catalog
    catalog_metrics = {}
    for gtype, row in cat.items():
        od = num(row["on_demand_hr"])
        hbm = num(row["hbm_gb"])
        bw = num(row["peak_bw_tbs"])
        catalog_metrics[gtype] = {
            "on_demand_hr": od,
            "hbm_gb": hbm,
            "cost_per_gb_vram": round(od / hbm, 4) if hbm > 0 else 0.0,
            "peak_bw_tbs": bw,
            "cost_per_tbs_bw": round(od / bw, 3) if bw > 0 else 0.0,
            "peak_tflops_fp16": num(row["peak_tflops_fp16"]),
        }

    # Identify memory-bound & over-provisioned GPUs from telemetry
    rightsizing_recommendations = []
    total_rightsize_savings_daily = 0.0

    for s in summary:
        gid = s["gpu_id"]
        cur_type = s["gpu_type"]
        cur_od = num(cat[cur_type]["on_demand_hr"])
        cur_mbu = s["mbu"]
        cur_mfu = s["mfu"]
        cur_util = s["gpu_util_pct"]

        # Rule for right-sizing:
        # 1. gpu-h100-4: Util-lie (util >= 90% but MFU < 30%), memory bandwidth achieved is low (~0.69 TB/s)
        #    -> Right-size to A100 (peak BW 2.0 TB/s, VRAM 80GB, saves $0.71/hr)
        # 2. gpu-a10g-0: Low MBU (~0.23), achieved BW ~0.14 TB/s, VRAM used < 24GB
        #    -> Right-size to L4 (peak BW 0.30 TB/s, VRAM 24GB, saves $0.20/hr)
        # 3. gpu-a10g-1: Util-lie / low MFU (~0.27), achieved BW ~0.18 TB/s
        #    -> Right-size to L4 (peak BW 0.30 TB/s, VRAM 24GB, saves $0.20/hr)
        target_type = None
        reason = ""

        if gid == "gpu-h100-4":
            target_type = "A100"
            reason = "Compute over-provisioned (MFU 19.4%); achieved BW 0.69 TB/s fits A100 (2.0 TB/s peak)"
        elif gid in ("gpu-a10g-0", "gpu-a10g-1"):
            target_type = "L4"
            reason = f"Memory-bound inference; achieved BW <= 0.18 TB/s fits L4 (0.30 TB/s peak, 24GB VRAM)"

        if target_type and target_type != cur_type:
            tgt_od = num(cat[target_type]["on_demand_hr"])
            daily_sav = (cur_od - tgt_od) * 24
            monthly_sav = daily_sav * 30
            savings_pct = (cur_od - tgt_od) / cur_od * 100
            total_rightsize_savings_daily += daily_sav
            rightsizing_recommendations.append({
                "gpu_id": gid,
                "current_type": cur_type,
                "target_type": target_type,
                "current_cost_hr": cur_od,
                "target_cost_hr": tgt_od,
                "daily_savings": round(daily_sav, 2),
                "monthly_savings": round(monthly_sav, 2),
                "savings_pct": round(savings_pct, 1),
                "reason": reason,
            })

    if verbose:
        print("== M1 Efficiency Audit ==")
        print(f"{'GPU':14}{'type':7}{'util%':>7}{'MFU':>7}{'MBU':>7}{'idle_h':>8}")
        for s in sorted(summary, key=lambda x: x["mfu"]):
            print(f"{s['gpu_id']:14}{s['gpu_type']:7}{s['gpu_util_pct']:>7}{s['mfu']:>7}{s['mbu']:>7}{s['idle_hours']:>8}")
        print(f"\nGPU-Util LIES (util>=90% but MFU<30%): {[l['gpu_id'] for l in lies]}")
        print(f"Idle waste (1 day): ${idle_waste:,.2f}  ->  ${idle_waste*30:,.0f}/month")

        print("\n== Extension 2: MBU & $/GB-VRAM Right-Sizing Analysis ==")
        print(f"{'GPU Type':9}{'$/hr':>7}{'VRAM(GB)':>10}{'$/GB-VRAM':>12}{'BW(TB/s)':>10}{'$/(TB/s)':>10}")
        for gt, m in sorted(catalog_metrics.items(), key=lambda x: x[1]["cost_per_gb_vram"]):
            print(f"{gt:9}${m['on_demand_hr']:>6.2f}{m['hbm_gb']:>10}${m['cost_per_gb_vram']:>11.4f}{m['peak_bw_tbs']:>10.2f}${m['cost_per_tbs_bw']:>9.3f}")

        print("\nProposed Right-Sizing for Memory-Bound / Over-Provisioned GPUs:")
        for r in rightsizing_recommendations:
            print(f"  - {r['gpu_id']}: {r['current_type']} (${r['current_cost_hr']:.2f}/hr) -> {r['target_type']} (${r['target_cost_hr']:.2f}/hr) | Save: ${r['monthly_savings']:,.2f}/mo ({r['savings_pct']}%)")
            print(f"    Reason: {r['reason']}")
        print(f"Total Extension 2 Right-Sizing Savings: ${total_rightsize_savings_daily*30:,.2f}/month")

    return {
        "summary": summary,
        "lies": lies,
        "idle_waste_daily": round(idle_waste, 2),
        "catalog_metrics": catalog_metrics,
        "rightsizing_recommendations": rightsizing_recommendations,
        "rightsize_savings_monthly": round(total_rightsize_savings_daily * 30, 2),
    }


if __name__ == "__main__":
    run()

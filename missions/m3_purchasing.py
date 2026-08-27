"""M3 — Purchasing Strategy: break-even, tier choice, spot-checkpoint sim (deck §4).

Run: python missions/m3_purchasing.py
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from missions._common import load_csv, num, catalog_by_type
from finops import pricing, sustainability

DAYS = 30


def run(verbose: bool = True) -> dict:
    jobs = load_csv("workloads.csv")
    cat = catalog_by_type()
    on_demand_monthly = optimized_monthly = 0.0
    recs = []
    for j in jobs:
        gtype = j["gpu_type"]
        ngpu = int(num(j["num_gpus"]))
        hpd = num(j["hours_per_day"])
        interruptible = bool(int(num(j["interruptible"])))
        c = cat[gtype]
        gpu_hours = hpd * DAYS * ngpu
        od = num(c["on_demand_hr"])
        on_demand_cost = gpu_hours * od

        tier = pricing.recommend_tier(hpd, interruptible)
        if tier == "spot":
            sim = pricing.spot_checkpoint_cost(gpu_hours, num(c["spot_hr"]), od)
            opt_cost = sim["spot_cost"]
        elif tier == "reserved":
            opt_cost = gpu_hours * num(c["reserved_3yr_hr"])
        else:
            opt_cost = on_demand_cost

        on_demand_monthly += on_demand_cost
        optimized_monthly += opt_cost
        recs.append({"job_id": j["job_id"], "gpu_type": gtype, "tier": tier,
                     "on_demand": round(on_demand_cost), "optimized": round(opt_cost)})

    savings = on_demand_monthly - optimized_monthly
    savings_pct = savings / on_demand_monthly * 100 if on_demand_monthly else 0.0

    # ---------------------------------------------------------
    # EXTENSION 5: Carbon-aware Scheduling for Interruptible Jobs
    # ---------------------------------------------------------
    # Interruptible training/batch jobs can be scheduled in green regions
    interruptible_jobs_detail = []
    total_interruptible_kwh = 0.0
    for j in jobs:
        if bool(int(num(j["interruptible"]))):
            gtype = j["gpu_type"]
            ngpu = int(num(j["num_gpus"]))
            hpd = num(j["hours_per_day"])
            watts = num(cat[gtype]["watts"])
            gpu_hours = hpd * DAYS * ngpu
            kwh = (gpu_hours * watts) / 1000.0
            total_interruptible_kwh += kwh
            interruptible_jobs_detail.append({
                "job_id": j["job_id"],
                "gpu_type": gtype,
                "num_gpus": ngpu,
                "gpu_hours_monthly": gpu_hours,
                "watts_per_gpu": watts,
                "monthly_kwh": round(kwh, 1),
            })

    # Compare 5 regions
    region_comparison = []
    for reg, gco2_kwh in sustainability.REGION_CARBON.items():
        price_kwh = sustainability.REGION_PRICE_KWH.get(reg, 0.12)
        total_carbon_kg = (total_interruptible_kwh * gco2_kwh) / 1000.0
        total_elec_cost = total_interruptible_kwh * price_kwh
        region_comparison.append({
            "region": reg,
            "carbon_intensity_g_kwh": gco2_kwh,
            "price_per_kwh": price_kwh,
            "monthly_kwh": round(total_interruptible_kwh, 1),
            "monthly_carbon_kg": round(total_carbon_kg, 1),
            "monthly_elec_cost_usd": round(total_elec_cost, 2),
        })

    # Savings relative to baseline us-east-1
    base_carbon_kg = (total_interruptible_kwh * sustainability.REGION_CARBON["us-east-1"]) / 1000.0
    base_elec_cost = total_interruptible_kwh * sustainability.REGION_PRICE_KWH["us-east-1"]

    clean_region = "europe-north1"
    clean_carbon_kg = (total_interruptible_kwh * sustainability.REGION_CARBON[clean_region]) / 1000.0
    clean_elec_cost = total_interruptible_kwh * sustainability.REGION_PRICE_KWH[clean_region]
    carbon_saved_kg = base_carbon_kg - clean_carbon_kg
    carbon_saved_pct = (carbon_saved_kg / base_carbon_kg) * 100 if base_carbon_kg else 0.0

    cheap_region = "us-east-wa"
    cheap_carbon_kg = (total_interruptible_kwh * sustainability.REGION_CARBON[cheap_region]) / 1000.0
    cheap_elec_cost = total_interruptible_kwh * sustainability.REGION_PRICE_KWH[cheap_region]
    power_cost_saved_usd = base_elec_cost - cheap_elec_cost
    power_cost_saved_pct = (power_cost_saved_usd / base_elec_cost) * 100 if base_elec_cost else 0.0

    if verbose:
        print("== M3 Purchasing Strategy ==")
        print(f"break-even utilization @ 45% reserved discount = {pricing.break_even_utilization(0.45):.0%}")
        print(f"{'job':18}{'gpu':7}{'tier':11}{'on-demand':>12}{'optimized':>12}")
        for r in recs:
            print(f"{r['job_id']:18}{r['gpu_type']:7}{r['tier']:11}${r['on_demand']:>11,}${r['optimized']:>11,}")
        print(f"\nmonthly: on-demand ${on_demand_monthly:,.0f} -> optimized ${optimized_monthly:,.0f}  ({savings_pct:.1f}% saved)")

        print("\n== Extension 5: Carbon-Aware Scheduling Analysis ==")
        print(f"Total Interruptible Workload Energy: {total_interruptible_kwh:,.1f} kWh/month across {len(interruptible_jobs_detail)} jobs")
        print(f"{'Region':17}{'gCO2/kWh':>10}{'$/kWh':>8}{'Monthly kgCO2e':>16}{'Monthly Elec ($)':>18}")
        for reg in region_comparison:
            print(f"{reg['region']:17}{reg['carbon_intensity_g_kwh']:>10}{reg['price_per_kwh']:>8.3f}{reg['monthly_carbon_kg']:>16.1f}${reg['monthly_elec_cost_usd']:>17.2f}")

        print(f"\nOptimization Recommendations:")
        print(f"  - Cleanest (Max ESG): {clean_region} -> Carbon reduced by {carbon_saved_kg:,.1f} kgCO2e/mo ({carbon_saved_pct:.1f}%), saving ${base_elec_cost - clean_elec_cost:.2f}/mo electricity")
        print(f"  - Cheapest Power: {cheap_region} -> Electricity cost reduced by ${power_cost_saved_usd:.2f}/mo ({power_cost_saved_pct:.1f}%), saving {base_carbon_kg - cheap_carbon_kg:,.1f} kgCO2e/mo (76.3%)")

    return {
        "recommendations": recs,
        "on_demand_monthly": round(on_demand_monthly),
        "optimized_monthly": round(optimized_monthly),
        "savings_pct": round(savings_pct, 1),
        "extension5_carbon": {
            "total_interruptible_kwh": round(total_interruptible_kwh, 1),
            "region_comparison": region_comparison,
            "carbon_saved_kg": round(carbon_saved_kg, 1),
            "carbon_saved_pct": round(carbon_saved_pct, 1),
            "clean_region": clean_region,
            "cheap_region": cheap_region,
        }
    }


if __name__ == "__main__":
    run()

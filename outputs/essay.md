# NimbusAI: GPU FinOps Optimization Technical Write-Up

Target Audience: Executive Leadership and Engineering Steering Committee

## 1. Baseline vs. Optimized Spend and Unit Economics

At NimbusAI, the initial unoptimized infrastructure posture suffered from severe cost inefficiency across both inference and training fleets.

### Financial Summary
- Baseline Monthly Spend: ,133 per month (comprising ,466/month inference and ,667/month training and dedicated GPU workloads).
- Optimized Monthly Spend: ,626 per month.
- Total Monthly Savings: ,507 per month, representing a 46.1% overall reduction in cloud GPU expenditure.

### Unit Economics ($/1M-Token)
Inference efficiency is evaluated via unit economics ($/1M-token) rather than simple hourly instance rates ($/GPU-hour). 
- Baseline Inference Unit Cost: .488 per 1M tokens (.87 per day across 2,400 requests and 7.53M tokens).
- Optimized Inference Unit Cost: .126 per 1M tokens (.48 per day).
- Unit Cost Reduction: 82.6% drop in cost per million tokens served.

This proves that measuring $/1M-token captures utilization and algorithmic optimizations that $/GPU-hour completely conceals.

## 2. FinOps Lever Breakdown and Contribution Analysis

The total monthly cost reduction of ,507 is delivered by four core FinOps levers:

| Lever | Monthly Savings | Share of Total Savings | Primary Mechanism |
|---|---|---|---|
| Purchasing Strategy (Spot / Reserved) | ,040 | 80.3% | Commitment discounts and spot-checkpointing |
| Inference Optimization | ,212 | 9.7% | Model cascade, prompt caching, batch API |
| Right-sizing Util-Lies |  | 5.2% | Downsizing compute-overprovisioned instances |
| Eliminating Idle Waste |  | 4.8% | Automated shutdown of overnight idle GPUs |

### Why Purchasing Strategy Contributes the Most
Purchasing optimization contributes over 80% of dollar savings because training and dedicated inference workloads consume large, multi-GPU clusters continuously.
- Reserved Instances: Workloads operating at duty cycles >= 55% (the break-even utilization threshold for 45% 3-year commitment discount) were converted from on-demand to 3-year Reserved instances. Steady 24/7 inference jobs (job-infer-chat on A10G, job-infer-rag on A100, job-infer-search on L4) saved ,240/month.
- Spot Instances with Checkpointing: Interruptible training workloads (e.g. job-train-llm on 8x H100, job-train-embed on 4x A100) were converted to Spot instances. Incorporating a 5% hourly interrupt rate and a 3% checkpoint overhead, spot simulation achieved a net 39.1% savings across all workloads (,800/month saved on training jobs alone).

### Inference Optimization Mechanics
Although inference represents a smaller absolute dollar base in the current prototype phase, its 82.6% efficiency leap is critical as traffic scales:
- Cascade Routing: 80% of incoming user requests require low reasoning and are routed to small models (.20 in / .40 out per 1M tokens) instead of large models (.00 in / .00 out per 1M tokens), yielding a 15x baseline reduction.
- Prompt Caching: System prompt prefixes in chat and RAG pipelines receive a 90% discount on cached tokens.
- Batch API: Offline nightly evaluations receive a 50% discount.
- Multiplicative Discount Stack: For batched requests with 100% cache hit, the effective cost fraction is 0.50 * 0.10 = 0.05 (a 95% total discount).

## 3. The GPU-Util Lie and Financial Impact

### Identifying the Lie
Telemetry auditing in Mission 1 identified two specific GPUs exhibiting the GPU-Util Lie (utilization >= 90% but MFU < 30%):
- gpu-h100-4: Displayed 98.2% GPU-Util on nvidia-smi, but achieved only 19.4% MFU (192.3 achieved TFLOPS out of 990 peak FP16 TFLOPS) and 20.7% MBU (0.69 TB/s out of 3.35 TB/s peak bandwidth).
- gpu-a10g-1: Displayed 96.9% GPU-Util, but achieved only 26.8% MFU (33.5 achieved TFLOPS out of 125 peak FP16 TFLOPS) and 30.2% MBU.

### Root Cause and Technical Mechanism
The standard nvidia-smi metric (GPU-Util %) simply measures the fraction of time that any GPU execution kernel was active on the device clock. It does not measure whether Tensor Cores were executing floating-point math or idling. The discrepancy is caused by:
1. Memory Bandwidth Stalls: The GPU memory controller is saturated or waiting on high-latency DRAM/HBM access during token decoding, leaving computational ALUs idle while the clock registers 100% active.
2. Low Arithmetic Intensity: Operating below the Roofline ridge point (e.g. 1-2 FLOP/byte during autoregressive decode vs H100 ridge point of 295 FLOP/byte).
3. Kernel Launch Latency and Small Batch Sizes: Frequent small tensor launches cause CPU-GPU synchronization bottlenecks.

### Financial Impact
Paying .50/hour for an H100 that only delivers A100-level compute FLOPs wastes .71/hour (.20 per month per GPU). Across an enterprise fleet of dozens of GPUs, relying on naive GPU-Util creates a false sense of high utilization while leaking tens of thousands of dollars monthly in underutilized silicon.

## 4. Completed Extensions: Methodologies, Measured Results, and Insights

### Extension 2: Right-Sizing Based on MBU and Cost per GB VRAM
- Location: Implemented in missions/m1_efficiency_audit.py.
- Methodology: Evaluated the full hardware catalog across on-demand cost, VRAM capacity, cost per GB VRAM ($/GB-VRAM), peak memory bandwidth, and cost per unit bandwidth ($/TB/s). Evaluated memory-bound inference telemetry to right-size instances where VRAM and achieved bandwidth fit lower tiers.

Catalog Cost Metrics:
- MI300X: .95/hr, 192 GB VRAM (.0102/GB-VRAM), 5.30 TB/s BW (.368 per TB/s BW) - Most cost-effective VRAM and bandwidth.
- A100 (80GB): .79/hr, 80 GB VRAM (.0224/GB-VRAM), 2.00 TB/s BW (.895 per TB/s BW).
- B200: .09/hr, 192 GB VRAM (.0265/GB-VRAM), 8.00 TB/s BW (.636 per TB/s BW).
- H200: .95/hr, 141 GB VRAM (.0280/GB-VRAM), 4.80 TB/s BW (.823 per TB/s BW).
- H100: .50/hr, 80 GB VRAM (.0312/GB-VRAM), 3.35 TB/s BW (.746 per TB/s BW).
- L4: .80/hr, 24 GB VRAM (.0333/GB-VRAM), 0.30 TB/s BW (.667 per TB/s BW).
- A10G: .00/hr, 24 GB VRAM (.0417/GB-VRAM), 0.60 TB/s BW (.667 per TB/s BW).

Right-Sizing Results:
- gpu-h100-4: Downsized from H100 (.50/hr) to A100 (.79/hr) based on achieved compute and bandwidth needs, saving .20/month (28.4% savings).
- gpu-a10g-0: Downsized from A10G (.00/hr) to L4 (.80/hr), saving .00/month (20.0% savings).
- gpu-a10g-1: Downsized from A10G (.00/hr) to L4 (.80/hr), saving .00/month (20.0% savings).
- Total Extension 2 Monthly Savings: .20 per month.

Key Insight: Why not simply pick the lowest $/GPU-hr instance?
In LLM inference, memory bandwidth dictates token generation speed. Selecting an underpowered GPU with inadequate memory bandwidth causes token generation throughput to collapse. To serve the same request volume, the system would need multiple additional instances, driving total $/1M-token higher despite lower individual instance prices. True right-sizing balances VRAM capacity, memory bandwidth, and compute FLOPs against the workload arithmetic intensity.

### Extension 5: Carbon-Aware Scheduling for Interruptible Workloads
- Location: Implemented in missions/m3_purchasing.py and integrated with finops/sustainability.py.
- Methodology: Analyzed all 5 interruptible workloads (job-train-llm, job-train-embed, job-finetune, job-dev-sandbox, job-batch-eval) totaling 4,227.0 kWh/month. Simulated deployment across 5 global cloud regions with varying carbon intensities and electricity prices.

Regional Analysis Table:
- us-east-1 (Baseline): 380 gCO2/kWh, .120/kWh | 1,606.3 kgCO2e/month | .24/month electricity.
- us-west-2 (Oregon): 120 gCO2/kWh, .070/kWh | 507.2 kgCO2e/month | .89/month electricity.
- europe-north1 (Norway Hydro): 30 gCO2/kWh, .090/kWh | 126.8 kgCO2e/month | .43/month electricity.
- europe-central2 (Poland Coal): 660 gCO2/kWh, .180/kWh | 2,789.8 kgCO2e/month | .86/month electricity.
- us-east-wa (Washington Hydro): 90 gCO2/kWh, .055/kWh | 380.4 kgCO2e/month | .49/month electricity.

Measured Results:
- Cleanest Region (Max ESG): Relocating interruptible workloads to europe-north1 reduces emissions from 1,606.3 kgCO2e to 126.8 kgCO2e per month, saving 1,479.5 kgCO2e/month (a 92.1% carbon reduction) while trimming electricity cost by .81/month.
- Cheapest Energy Region: Relocating to us-east-wa cuts power cost from .24 to .49 per month (a 54.2% power cost reduction) while achieving a 76.3% carbon reduction (saving 1,225.8 kgCO2e/month).

Key Insight:
Interruptible training and batch jobs are non-realtime and latency-tolerant. Shifting compute to green hydro grids achieves massive decarbonization without impacting end-user experience, proving that environmental sustainability and financial cost optimization align directly.

## 5. Strategic Recommendations for NimbusAI FinOps Leadership

If appointed as FinOps Lead at NimbusAI, the following three prioritized initiatives will be executed:

### Action 1: Immediate Procurement Policy and Idle Governance (Days 1 to 14)
- Mandate Spot instances with automated checkpointing (via Ray Train / PyTorch Lightning to S3) for all batch and training pipelines.
- Deploy automated TTL scripts and Prometheus idle alerts to terminate instances with GPU-Util < 10% for > 30 minutes.
- Financial Outcome: Unlocks ,640/month in immediate savings with zero application code refactoring.

### Action 2: Gateway Inference Architecture and Commitment Lock-In (Month 1)
- Standardize the LLM serving gateway (LiteLLM / vLLM) with default Cascade routing and Prefix Prompt Caching.
- Execute 3-year Reserved Instance commitments for verified 24/7 baseline inference workloads (Chat, RAG).
- Financial Outcome: Drops unit inference cost by 82.6% (.488 down to .126 per 1M tokens), protecting company margins as user traffic scales.

### Action 3: Departmental Chargeback and Carbon-Aware Workload Orchestration (Months 2 to 3)
- Enforce mandatory tagging rules via Kubernetes admission controllers to elevate tag coverage from 92% to 100%, migrating from showback to active FOCUS-compliant chargeback across business units (Search, RAG, Assistant, Eval).
- Implement multi-region scheduler policies to automatically dispatch heavy training jobs to low-carbon, low-cost regions (europe-north1 and us-east-wa).
- Strategic Outcome: Establishes complete financial accountability per engineering team while eliminating over 1.4 tonnes of CO2e monthly.

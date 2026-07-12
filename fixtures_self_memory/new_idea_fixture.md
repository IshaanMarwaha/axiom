### I just went long $HLIT here's the thesis:

AI workloads are shifting from bursty inference to persistent, streaming agent traffic that never sleeps. That is a fundamentally different load profile than anything cable-modem infrastructure was designed to carry, and Harmonic is the only vendor that has already shipped a working virtualization layer for it.

Harmonic's CableOS software turns a physical cable head-end into a software-defined core the same way NVIDIA is turning cell towers into edge-AI nodes with Nokia. Once an operator adopts CableOS, adding GPU capacity at the edge becomes a software rollout instead of a multi-year physical rebuild.

The backlog has been building quietly. Book-to-bill has stayed well above 1x for three straight quarters, and the legacy video divestiture makes the headline revenue print look messy even though the recurring virtualization business is compounding underneath it.

Risk case: two operators represent the bulk of near-term bookings, so any pause in their capex plans hits the model directly. I am sizing around that concentration risk rather than ignoring it.

### Trade ideas for next week:

**New long idea: $POWI (Power Integrations)**

Everyone is crowding into $NVDA and $NVTS on the GaN power story, but I think the actual bottleneck sits one layer down, in the chips that step 800V rack power down to something silicon can use without stacking components. POWI's single-chip 1700V part is the only one on the market that clears the coming 800V rack transition without extra failure points.

$NVTS tops out at 650V and has to stack multiple parts to reach 800V, which is exactly the kind of engineering compromise a hyperscaler data center does not want near a seven-figure rack. $NVDA's own roadmap for the next-generation rack assumes an 800V DC bus, which plays straight into POWI's existing headroom.

POWI did not design this chip for AI at all — it came out of unstable-grid and EV work — but the timing lines up so well with the rack-power inflection that I think the market has not repriced it yet. Balance sheet is clean, zero debt, and the PowiGaN segment is growing well ahead of the legacy appliance business that still dominates the reported mix.

Add $WATCH to the watchlist

No position yet, just flagging it for later — smaller cap, thin volume, want to see one more earnings print before sizing anything.

**New long idea: $LONGX**

This is the deep-dive writeup, the one that goes long because I want to stress-test the chunker's oversize-entry handling as much as I want to stress-test the thesis itself. LONGX sits at the intersection of three trends I think are underpriced right now: on-device inference, edge power delivery, and the data-labeling layer that feeds frontier model training. None of the three trends are new on their own, but the combination sitting inside a single balance sheet is unusual, and unusual combinations tend to get mispriced by a market that still screens on single-factor narratives.

Start with the on-device angle. Every major phone and laptop vendor has committed to shipping local inference silicon within the next two product cycles, and LONGX supplies the interconnect IP that lets a heterogeneous compute cluster — CPU, NPU, and a small on-package accelerator — share memory bandwidth without falling back to a slow software bridge. That IP block has been designed into three of the last four flagship SoCs from the vendors that matter, and licensing revenue recognized against those design wins has not shown up in the model yet because the underlying phones have not shipped.

Now the power angle, which rhymes with the POWI thesis above but is not the same trade. LONGX's power-management division makes a mid-voltage regulator that sits between the 48V rack bus and the sub-1V core rails modern accelerators need. It is not the sexiest part of the stack, but every rack redesign driven by the move to higher-density GPUs requires a regulator refresh, and LONGX has quietly become the second-source vendor at two of the three major ODMs building those racks. Second-source today reliably becomes first-source within two design cycles once qualification is complete, and the company's own commentary on the last call all but confirmed that timeline without saying so directly.

The third leg is the one most people miss entirely. LONGX has a small, overlooked data-services arm that does structured evaluation work for a handful of frontier labs — think automated red-teaming harnesses and benchmark curation rather than the raw labeling grunt work everyone associates with this category. Margins in that arm are far higher than the hardware segments, and management has started breaking it out as a separate line item, which is usually the first sign a company is getting ready to lean into a segment as a growth story rather than treat it as a rounding error buried in "other."

Sizing notes: I am not treating these three legs as equally proven. The hardware base is the known quantity — stable, modestly growing, easy to underwrite. The power-management refresh cycle is underway but under-modeled by anyone who has not read the ODM qualification schedules line by line, which is most of the sell side right now. The data-services arm is the one I am watching rather than sizing hard into yet, because a single quarter of disclosure is not a trend, it is a data point.

Put together: a hardware base business that is stable, a power-management refresh cycle that is underway and mispriced, and a high-margin data-services arm that is inflecting from a standing start. None of the three legs alone would be enough to get excited about. All three inflecting inside the same window, inside a balance sheet with no net debt and a management team that has started talking about capital allocation toward buybacks once the refresh capex tapers off, is the setup I am willing to size meaningfully into. I want to see one more quarter of the data-services line item called out separately before I add on strength, but the starter position is already on and I am comfortable letting it work.

One more thing worth flagging for anyone reading this later: the biggest single risk to the whole thesis is a demand-pull-forward scare in the base hardware business masking the two newer legs entirely in the headline numbers, the same way the POWI headline print looks worse than the underlying business because of a legacy divestiture. Read past the headline line on both names.

import 'dart:convert';
import 'dart:math';
import '../models/farm_models.dart';

class FieldIncomeBooster {
  final String id;
  final String category;
  final String title;
  final String howItWorks;
  final int minPerAcreInr;
  final int maxPerAcreInr;
  final double lerGain;
  final String sourceRef;

  const FieldIncomeBooster({
    required this.id,
    required this.category,
    required this.title,
    required this.howItWorks,
    required this.minPerAcreInr,
    required this.maxPerAcreInr,
    required this.lerGain,
    required this.sourceRef,
  });
}

const List<FieldIncomeBooster> kFieldBoosters = [
  FieldIncomeBooster(
    id: 'bund-pulses',
    category: 'Bund Crop',
    title: 'Black Gram / Cowpea on Field Bunds',
    howItWorks: 'Sow short-duration pulses on wet raised bunds without disturbing the main crop.',
    minPerAcreInr: 4500,
    maxPerAcreInr: 8500,
    lerGain: 0.14,
    sourceRef: 'ICAR-CRRI',
  ),
  FieldIncomeBooster(
    id: 'straw-mushroom',
    category: 'Allied Value',
    title: 'Paddy Straw Oyster Mushroom Units',
    howItWorks: 'Convert harvested crop residue into 28-day shaded mushroom beds.',
    minPerAcreInr: 12000,
    maxPerAcreInr: 22000,
    lerGain: 0.12,
    sourceRef: 'ICAR-DMR / KVK',
  ),
  FieldIncomeBooster(
    id: 'field-beekeeping',
    category: 'Allied',
    title: 'Field-Edge Apiculture (4 Honeybee Boxes)',
    howItWorks: 'Boosts cross-pollination yield by 12–18% while producing raw honey.',
    minPerAcreInr: 9000,
    maxPerAcreInr: 16500,
    lerGain: 0.10,
    sourceRef: 'National Bee Board (NBHM)',
  ),
  FieldIncomeBooster(
    id: 'fpo-grading',
    category: 'Market Value',
    title: 'Moisture-Graded Direct e-NAM / FPO Lot',
    howItWorks: 'Clean, dry to standard moisture, and auction via FPO/e-NAM for +8–14% realization.',
    minPerAcreInr: 5000,
    maxPerAcreInr: 11000,
    lerGain: 0.08,
    sourceRef: 'SFAC / e-NAM',
  ),
];

class ClaedeMetrics {
  final int? agroClimaticFit;
  final double supplyElasticity;
  final double landEquivalentRatio;
  final int adjustedBaseNetInr;
  final int adjustedBoosterNetInr;
  final int totalProjectedNetInr;
  final int stressCaseNetInr;
  final int roiPct;
  final double? dieselRateInrPerLitre;
  final int fuelCostDeltaInr;

  const ClaedeMetrics({
    required this.agroClimaticFit,
    required this.supplyElasticity,
    required this.landEquivalentRatio,
    required this.adjustedBaseNetInr,
    required this.adjustedBoosterNetInr,
    required this.totalProjectedNetInr,
    required this.stressCaseNetInr,
    required this.roiPct,
    required this.dieselRateInrPerLitre,
    required this.fuelCostDeltaInr,
  });
}

class ClaedeEngine {
  static ClaedeMetrics compute({
    required CropIncomePrediction crop,
    required double areaAcres,
    required Set<String> activeBoosterIds,
    required double priceShiftPct,
    required double yieldShiftPct,
    double? dieselInrPerLitre,
  }) {
    final excessShare = max(0.0, (crop.districtAcreSharePct ?? 0) / 100.0 - 0.25);
    final elasticity = max(0.68, min(1.0, 1.0 - 0.45 * excessShare));

    double boosterMid = 0;
    double lerSum = 0;
    for (final b in kFieldBoosters) {
      if (activeBoosterIds.contains(b.id)) {
        boosterMid += ((b.minPerAcreInr + b.maxPerAcreInr) / 2.0) * max(0.25, areaAcres);
        lerSum += b.lerGain;
      }
    }
    final ler = min(1.65, 1.0 + lerSum);

    final fuelDelta = (dieselInrPerLitre != null &&
            dieselInrPerLitre > 50 &&
            crop.fuelAndMachineryInr != null &&
            crop.fuelAndMachineryInr! > 0)
        ? (crop.fuelAndMachineryInr! * (1.0 - 90.0 / dieselInrPerLitre)).round()
        : 0;

    final priceMult = 1.0 + priceShiftPct / 100.0;
    final yieldMult = 1.0 + yieldShiftPct / 100.0;
    final adjGross = (crop.grossRevenueInr * priceMult * yieldMult * elasticity).round();
    // Keep the recommendation API's net return as the zero-change baseline. It
    // can include server-side costs and risk adjustments that this UI cannot
    // reconstruct from its summary response.
    final grossRevenueDelta = adjGross - crop.grossRevenueInr;
    final adjBaseNet = crop.expectedNetIncomeInr + (grossRevenueDelta * elasticity).round();
    final boosterMult = 1.0 + (priceShiftPct * 0.35 + yieldShiftPct * 0.4) / 100.0;
    final adjBoosterNet = max(0, (boosterMid * boosterMult).round());
    final totalNet = adjBaseNet + adjBoosterNet;
    final stressNet =
        (adjBaseNet - crop.grossRevenueInr * 0.18 * elasticity + adjBoosterNet * 0.85).round();
    final roi = crop.totalInputCostInr > 0 ? ((totalNet / crop.totalInputCostInr) * 100).round() : 0;

    return ClaedeMetrics(
      agroClimaticFit: crop.suitabilityScore,
      supplyElasticity: double.parse(elasticity.toStringAsFixed(2)),
      landEquivalentRatio: double.parse(ler.toStringAsFixed(2)),
      adjustedBaseNetInr: adjBaseNet,
      adjustedBoosterNetInr: adjBoosterNet,
      totalProjectedNetInr: totalNet,
      stressCaseNetInr: stressNet,
      roiPct: roi,
      dieselRateInrPerLitre: dieselInrPerLitre,
      fuelCostDeltaInr: fuelDelta,
    );
  }

  static String buildResearchJson({
    required MeasuredPlot plot,
    required bool isSowed,
    required CropIncomePrediction crop,
    required ClaedeMetrics metrics,
    double? petrolInrPerLitre,
  }) {
    return const JsonEncoder.withIndent('  ').convert({
      'framework': 'Agry-Key CLAEDE v1.1 (Flutter + Python FastAPI)',
      'timestampUtc': DateTime.now().toUtc().toIso8601String(),
      'location': plot.location.toJson(),
      'areaAcres': plot.areaAcres,
      'lifecycleState': isSowed ? 'POST_SOWING_INVARIANT_LOCKED' : 'PRE_SOWING_EQUILIBRIUM_PLANNING',
      'primaryCrop': crop.cropNameEn,
      'liveEnergyCoupling': {
        'petrolInrPerLitre': petrolInrPerLitre,
        'dieselInrPerLitre': metrics.dieselRateInrPerLitre,
        'fuelCostDeltaVsCacp90Inr': metrics.fuelCostDeltaInr,
      },
      'objectiveFormula':
          'E[Pi_total] = A * (Y * P * (1 - lambda * max(0, S_d - 0.25)) - C_nonfuel - C_fuel(P_diesel)) + sum_k Delta_Pi_k(A)',
      'metrics': {
        'ler': metrics.landEquivalentRatio,
        'supplyElasticity': metrics.supplyElasticity,
        'agroClimaticFitPct': metrics.agroClimaticFit,
        'projectedCombinedNetInr': metrics.totalProjectedNetInr,
        'stressFloorNetInr': metrics.stressCaseNetInr,
        'roiPct': metrics.roiPct,
      },
    });
  }

  static String buildLatexBibtex({
    required MeasuredPlot plot,
    required bool isSowed,
    required CropIncomePrediction crop,
    required ClaedeMetrics metrics,
  }) {
    final year = DateTime.now().year;
    return '''% === Agry-Key CLAEDE v1.1 LaTeX Formulation ===
\\begin{equation}
\\mathbb{E}[\\Pi_{\\text{total}}] = A \\cdot \\Big( Y \\cdot P \\cdot \\big(1 - \\lambda \\max(0, S_d - 0.25)\\big) - C_{\\text{non-fuel}} - C_{\\text{fuel}}(P_{\\text{diesel}}) \\Big) + \\sum_{k \\in \\mathcal{B}(c)} \\Delta \\Pi_k(A)
\\end{equation}

% Location: ${plot.location.district}, ${plot.location.state} (${plot.areaAcres.toStringAsFixed(2)} acres, ${crop.cropNameEn})
% Mode: ${isSowed ? 'Post-Sowing Commitment-Locked' : 'Pre-Sowing Planning'} | LER: ${metrics.landEquivalentRatio}x | Projected Net: INR ${metrics.totalProjectedNetInr}

@misc{agrykey_claede_$year,
  title  = {CLAEDE: A Commitment-Locked, Energy-Coupled, Voice-First Agro-Economic Decision Engine for Smallholder Farmers},
  author = {Agry-Key Research Platform},
  year   = {$year}
}''';
  }
}

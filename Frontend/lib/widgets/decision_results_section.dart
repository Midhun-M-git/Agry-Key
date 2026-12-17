import 'decision_evidence.dart';
import 'package:flutter/material.dart';
import '../models/decision_plan.dart';

class DecisionResultsSection extends StatelessWidget {
  final DecisionPlanResponse plan;

  const DecisionResultsSection({super.key, required this.plan});

  static String _fmtNum(double? value, {int decimals = 2, String suffix = ''}) {
    if (value == null) return 'Not available';
    return '${value.toStringAsFixed(decimals)}$suffix';
  }

  static String _fmtInr(double? value) {
    if (value == null) return 'Not available';
    return '₹${value.toStringAsFixed(0)}';
  }

  @override
  Widget build(BuildContext context) {
    final alloc = plan.allocation;
    final ranking = plan.ranking;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _buildStatusBanner(),
        const SizedBox(height: 16),

        // Warnings & Missing Inputs
        if (plan.warnings.isNotEmpty || plan.missingInputs.isNotEmpty) ...[
          _buildWarningsAndMissingCard(),
          const SizedBox(height: 16),
        ],

        // C. Land Allocation (M4 Financial Optimization)
        _buildAllocationSection(alloc),
        const SizedBox(height: 16),

        // D. Constraints
        if (alloc.enforcedConstraints.isNotEmpty || alloc.omittedConstraints.isNotEmpty) ...[
          _buildConstraintsSection(alloc),
          const SizedBox(height: 16),
        ],

        // E. Independent Validation
        if (alloc.independentValidation != null) ...[
          _buildValidationSection(alloc.independentValidation!),
          const SizedBox(height: 16),
        ],

        // B. Ranked Crops (MCDA)
        _buildRankingSection(ranking),
        const SizedBox(height: 16),

        // F. Risk & Sensitivity
        if (alloc.scenarioReturnSummary != null || alloc.sensitivityAnalysis != null) ...[
          _buildRiskAndSensitivitySection(alloc),
          const SizedBox(height: 16),
        ],

        // G. Evidence, Provenance & Disclaimers
        _buildTransparencySection(),
      ],
    );
  }

  Widget _buildStatusBanner() {
    final status = plan.planStatus;
    Color bg;
    Color border;
    Color fg;
    IconData icon;
    String subtitle;

    switch (status) {
      case 'OPTIMAL':
        bg = Colors.green.shade50;
        border = Colors.green.shade400;
        fg = Colors.green.shade900;
        icon = Icons.check_circle_outline;
        subtitle = 'Mathematical optimum found subject to all verified constraints.';
        break;
      case 'FEASIBLE':
        bg = Colors.teal.shade50;
        border = Colors.teal.shade400;
        fg = Colors.teal.shade900;
        icon = Icons.verified_outlined;
        subtitle = 'Valid feasible allocation found (non-optimal / time-bounded).';
        break;
      case 'INFEASIBLE':
        bg = Colors.red.shade50;
        border = Colors.red.shade400;
        fg = Colors.red.shade900;
        icon = Icons.block;
        subtitle = 'No allocation satisfies all active land, water, budget, and crop-bound constraints simultaneously.';
        break;
      case 'INSUFFICIENT_DATA':
        bg = Colors.amber.shade50;
        border = Colors.amber.shade400;
        fg = Colors.amber.shade900;
        icon = Icons.info_outline;
        subtitle = 'Required agronomic, climate, or economic inputs are missing to produce a verified plan.';
        break;
      case 'UNBOUNDED':
      case 'TIME_LIMIT':
      case 'SOLVER_ERROR':
      default:
        bg = Colors.orange.shade50;
        border = Colors.orange.shade400;
        fg = Colors.orange.shade900;
        icon = Icons.warning_amber_rounded;
        subtitle = plan.allocation.solverMessage.isNotEmpty
            ? plan.allocation.solverMessage
            : 'Solver terminated with status $status.';
        break;
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: border, width: 1.5),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: fg, size: 28),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Plan Status: $status',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold, color: fg),
                ),
                const SizedBox(height: 4),
                Text(subtitle, style: TextStyle(fontSize: 13, color: fg)),
                const SizedBox(height: 4),
                Text(
                  'Farm Area: ${plan.farmContext.farmAreaHa.toStringAsFixed(4)} ha '
                  '(${plan.farmContext.state}, ${plan.farmContext.district})',
                  style: TextStyle(fontSize: 12, color: Colors.grey.shade800),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildWarningsAndMissingCard() {
    return Card(
      color: Colors.amber.shade50,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: Colors.amber.shade300),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (plan.missingInputs.isNotEmpty) ...[
              Text(
                'Missing Inputs (${plan.missingInputs.length})',
                style: TextStyle(fontWeight: FontWeight.bold, color: Colors.amber.shade900),
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: plan.missingInputs
                    .map(
                      (m) => Chip(
                        label: Text(m.displayLabel, style: const TextStyle(fontSize: 11)),
                        backgroundColor: Colors.white,
                        visualDensity: VisualDensity.compact,
                      ),
                    )
                    .toList(),
              ),
            ],
            if (plan.warnings.isNotEmpty) ...[
              if (plan.missingInputs.isNotEmpty) const SizedBox(height: 10),
              Text(
                'Warnings & Overrides',
                style: TextStyle(fontWeight: FontWeight.bold, color: Colors.amber.shade900),
              ),
              const SizedBox(height: 4),
              for (final w in plan.warnings)
                Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: Text('• $w', style: const TextStyle(fontSize: 12)),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildAllocationSection(FarmAllocationResponse alloc) {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'M4 Optimal Land Allocation',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold, color: Color(0xFF1B5E20)),
            ),
            const SizedBox(height: 4),
            Text(
              'Financial objective optimization (${alloc.solverMethod}) — separate from MCDA ranking scores.',
              style: TextStyle(fontSize: 11, color: Colors.grey.shade700),
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 12,
              runSpacing: 8,
              children: [
                _statChip('Objective Net Return', _fmtInr(alloc.objectiveValueInr)),
                _statChip('Allocated', '${alloc.allocatedAreaHa.toStringAsFixed(3)} ha'),
                _statChip('Unused Land', '${alloc.unusedAreaHa.toStringAsFixed(3)} ha'),
                _statChip('Total Cost', _fmtInr(alloc.totalCultivationCostInr)),
                if (alloc.totalIrrigationWaterM3 != null)
                  _statChip('Water Used', '${alloc.totalIrrigationWaterM3!.toStringAsFixed(1)} m³'),
              ],
            ),
            if (alloc.cropAllocations.isNotEmpty) ...[
              const Divider(height: 22),
              for (final item in alloc.cropAllocations)
                Container(
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: const Color(0xFFF6FBF6),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: Colors.green.shade200),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Expanded(
                            child: Text(
                              item.cropName,
                              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                            ),
                          ),
                          Text(
                            '${item.allocatedAreaHa.toStringAsFixed(3)} ha (${item.allocatedPctOfFarm.toStringAsFixed(1)}%)',
                            style: TextStyle(fontWeight: FontWeight.bold, color: Colors.green.shade900),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        'Expected Return: ${_fmtInr(item.expectedTotalNetReturnInr)} '
                        '(${_fmtInr(item.expectedNetReturnPerHaInr)}/ha) • '
                        'Cost: ${_fmtInr(item.totalCultivationCostInr)}',
                        style: const TextStyle(fontSize: 12),
                      ),
                      if (item.mcdaRank != null || item.mcdaScore != null)
                        Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Text(
                            'MCDA Rank #${item.mcdaRank ?? '-'} • MCDA Score: ${_fmtNum(item.mcdaScore, decimals: 1)}',
                            style: TextStyle(fontSize: 11, color: Colors.grey.shade700),
                          ),
                        ),
                      if (item.portfolioDependent && item.portfolioDependencyReasons.isNotEmpty)
                        Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Text(
                            'Portfolio note: ${item.portfolioDependencyReasons.join(' ')}',
                            style: TextStyle(fontSize: 11, color: Colors.blue.shade900),
                          ),
                        ),
                    ],
                  ),
                ),
            ] else if (alloc.allocationSummary.isNotEmpty) ...[
              const SizedBox(height: 10),
              Text(alloc.allocationSummary, style: const TextStyle(fontSize: 12)),
            ],
            if (alloc.excludedCrops.isNotEmpty) ...[
              const Divider(height: 20),
              const Text(
                'Excluded from M4 Optimization',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: Colors.red),
              ),
              const SizedBox(height: 4),
              for (final ex in alloc.excludedCrops)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    '• ${ex.cropName} [${ex.exclusionCategory}]: '
                    '${ex.reasons.isNotEmpty ? ex.reasons.join(" ") : "Excluded from LP/MILP optimization."}'
                    '${ex.missingInputs.isNotEmpty ? " (Missing: ${ex.missingInputs.join(", ")})" : ""}',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
            ],
            if (alloc.conditionalCropsSeparated.isNotEmpty) ...[
              const Divider(height: 20),
              Text(
                'Conditional Crops Separated from Primary Allocation',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: Colors.orange.shade900),
              ),
              const SizedBox(height: 4),
              for (final sep in alloc.conditionalCropsSeparated)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    '• ${sep.cropName} (${sep.feasibilityStatus}): '
                    '${sep.reasons.isNotEmpty ? sep.reasons.join(" ") : "Requires conditional crop inclusion to optimize."}',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildConstraintsSection(FarmAllocationResponse alloc) {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Constraints Summary', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            for (final c in alloc.enforcedConstraints)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.lock_outline, color: Colors.green, size: 20),
                title: Text('${c.constraintName} (${c.areaScope ?? c.unit})'),
                subtitle: Text(
                  'Limit: ${_fmtNum(c.limitValue)} ${c.unit} • '
                  'Used: ${_fmtNum(c.usedValue)} • '
                  'Slack: ${_fmtNum(c.slackValue)} '
                  '(${_fmtNum(c.utilizationPct, decimals: 1, suffix: '%')})',
                  style: const TextStyle(fontSize: 12),
                ),
              ),
            for (final o in alloc.omittedConstraints)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.lock_open_outlined, color: Colors.grey, size: 20),
                title: Text('${o.constraintName} (Not Enforced)'),
                subtitle: Text(
                  o.omissionReason ?? o.notes ?? 'Constraint was not enforced for this run.',
                  style: const TextStyle(fontSize: 12),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildValidationSection(IndependentValidation val) {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  val.isValid ? Icons.verified : Icons.error_outline,
                  color: val.isValid ? Colors.green : Colors.red,
                ),
                const SizedBox(width: 8),
                Text(
                  val.isValid
                      ? 'Independent Validation: PASSED'
                      : 'Independent Validation: VIOLATIONS FOUND',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                ),
              ],
            ),
            const SizedBox(height: 6),
            for (final v in val.violations)
              Text('• Violation: $v', style: TextStyle(color: Colors.red.shade800, fontSize: 12)),
            for (final chk in val.checks)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  '${chk.passed ? "✓" : "✗"} ${chk.checkName}: ${chk.detail}',
                  style: const TextStyle(fontSize: 12),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildRankingSection(CropRankingResponse ranking) {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'M3 MCDA Crop Ranking',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold, color: Color(0xFF1B5E20)),
            ),
            const SizedBox(height: 4),
            Text(
              ranking.recommendationSummary,
              style: TextStyle(fontSize: 12, color: Colors.grey.shade800),
            ),
            if (ranking.primaryRankedCrops.isNotEmpty) ...[
              const SizedBox(height: 12),
              const Text('Primary Ranked Crops', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 6),
              for (final crop in ranking.primaryRankedCrops) _buildRankedCropTile(crop),
            ],
            if (ranking.conditionalRankedCrops.isNotEmpty) ...[
              const SizedBox(height: 12),
              const Text('Conditional Crops', style: TextStyle(fontWeight: FontWeight.bold, color: Colors.orange)),
              const SizedBox(height: 6),
              for (final crop in ranking.conditionalRankedCrops) _buildRankedCropTile(crop),
            ],
            if (ranking.excludedCrops.isNotEmpty) ...[
              const SizedBox(height: 12),
              const Text('Excluded Crops', style: TextStyle(fontWeight: FontWeight.bold, color: Colors.red)),
              const SizedBox(height: 6),
              for (final ex in ranking.excludedCrops)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: Text('${ex.cropName} (${ex.feasibilityStatus})'),
                  subtitle: Text(ex.exclusionReasons.join(' '), style: const TextStyle(fontSize: 12)),
                ),
            ],
            if (ranking.weightConfiguration != null) ...[
              const Divider(height: 20),
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text(
                  'MCDA Criterion Weights (${ranking.weightConfiguration!.weightsVersion}'
                  '${ranking.weightConfiguration!.isProvisional ? " • Provisional" : ""})',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                ),
                children: [
                  if (ranking.weightConfiguration!.provisionalNotice.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(
                        ranking.weightConfiguration!.provisionalNotice,
                        style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.grey.shade700),
                      ),
                    ),
                  Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: ranking.weightConfiguration!
                        .asMap()
                        .entries
                        .map((e) => _statChip(e.key, '${(e.value * 100).toStringAsFixed(0)}%'))
                        .toList(),
                  ),
                  const SizedBox(height: 6),
                ],
              ),
            ],
            if (ranking.sensitivityAnalysis != null && ranking.sensitivityAnalysis!.scenarios.isNotEmpty) ...[
              const Divider(height: 16),
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text(
                  'MCDA Weight Sensitivity (${ranking.sensitivityAnalysis!.rankStabilityLabel} stability)',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                ),
                children: [
                  if (ranking.sensitivityAnalysis!.methodologyNote.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(
                        ranking.sensitivityAnalysis!.methodologyNote,
                        style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.grey.shade700),
                      ),
                    ),
                  for (final sc in ranking.sensitivityAnalysis!.scenarios)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(
                        '• ${sc.scenarioName}: Top=${sc.topCropId ?? "N/A"}'
                        '${sc.rankChangesFromBaseline.isNotEmpty ? " • Changes: ${sc.rankChangesFromBaseline.entries.map((e) => "${e.key}:${e.value >= 0 ? "+${e.value}" : "${e.value}"}").join(", ")}" : ""}',
                        style: const TextStyle(fontSize: 12),
                      ),
                    ),
                  const SizedBox(height: 6),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildRankedCropTile(RankedCropRecommendation crop) {
    final fin = crop.financialSummary;
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      title: Text(
        '#${crop.priorityRank} ${crop.cropName} (${crop.feasibilityStatus})',
        style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
      ),
      subtitle: Text(
        'MCDA Score: ${crop.totalScore != null ? crop.totalScore!.toStringAsFixed(1) : "N/A"} • '
        'Evidence: ${crop.evidenceCoveragePct.toStringAsFixed(0)}% (${crop.evidenceQuality}) • '
        'Net Return/ha: ${_fmtInr(fin.expectedNetReturnPerHaInr)}',
        style: const TextStyle(fontSize: 12),
      ),
      children: [
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              DecisionEvidence(price: fin.priceEvidence),
              if (crop.qualificationWarnings.isNotEmpty)
                for (final qw in crop.qualificationWarnings)
                  Text('⚠ $qw', style: TextStyle(fontSize: 12, color: Colors.orange.shade900)),
              if (crop.missingInputs.isNotEmpty)
                Text(
                  'Missing evidence: ${crop.missingInputs.join(', ')}',
                  style: TextStyle(fontSize: 11, color: Colors.grey.shade700),
                ),
              const SizedBox(height: 6),
              for (final crit in crop.criterionScores)
                Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: Text(
                    '• ${crit.criterionName}: '
                    '${crit.normalizedScore != null ? crit.normalizedScore!.toStringAsFixed(1) : "N/A"} '
                    '[${crit.evidenceStatus}]'
                    '${crit.sourceProvenance != null ? " (${crit.sourceProvenance})" : ""}',
                    style: const TextStyle(fontSize: 11),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildRiskAndSensitivitySection(FarmAllocationResponse alloc) {
    final scen = alloc.scenarioReturnSummary;
    final sens = alloc.sensitivityAnalysis;

    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Risk Scenarios & Sensitivity', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
            if (scen != null && scen.available) ...[
              const SizedBox(height: 8),
              Wrap(
                spacing: 10,
                runSpacing: 8,
                children: [
                  _statChip('Conservative', _fmtInr(scen.conservativeTotalNetReturnInr)),
                  _statChip('Expected', _fmtInr(scen.expectedTotalNetReturnInr)),
                  _statChip('Optimistic', _fmtInr(scen.optimisticTotalNetReturnInr)),
                ],
              ),
              if (scen.disclaimer.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(scen.disclaimer, style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.grey.shade700)),
                ),
            ],
            if (sens != null && sens.scenarios.isNotEmpty) ...[
              const Divider(height: 20),
              Text('Sensitivity Runs (${sens.scenarioCount})', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
              const SizedBox(height: 6),
              for (final s in sens.scenarios)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    '• ${s.scenarioName} [${s.solverStatus}]: '
                    '${s.allocatedAreaHa.toStringAsFixed(2)} ha, '
                    'Return ${_fmtInr(s.expectedNetReturnInr)}',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildTransparencySection() {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: Text(
                'Input Provenance (${plan.inputProvenance.length})',
                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14),
              ),
              children: [
                for (final entry in plan.inputProvenance.entries)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text('${entry.key}: ${entry.value.value ?? "Not provided"} ${entry.value.unit}'),
                    subtitle: Text(
                      'Quality: ${entry.value.dataQuality} • Status: ${entry.value.missingStatus}'
                      '${entry.value.source != null ? " • Source: ${entry.value.source}" : ""}'
                      '${entry.value.notes != null ? "\n${entry.value.notes}" : ""}',
                      style: const TextStyle(fontSize: 11),
                    ),
                  ),
              ],
            ),
            if (plan.disclaimers.isNotEmpty) ...[
              const Divider(),
              for (final d in plan.disclaimers)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(d, style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.grey.shade700)),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _statChip(String label, String value) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: Colors.grey.shade100,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: TextStyle(fontSize: 10, color: Colors.grey.shade700)),
          Text(value, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
        ],
      ),
    );
  }
}

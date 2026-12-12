import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../models/farm.dart';
import '../services/decision_service.dart';
import '../services/profit_service.dart';

/// Farmer-scoped Profit Intelligence screen.
///
/// Runs POST /api/v1/profit/predict against the authenticated farmer's saved
/// farm profile, displays ranked crop projections with budget feasibility and
/// recommendation categories, and lists previously stored predictions.
class ProfitIntelligenceScreen extends ConsumerStatefulWidget {
  const ProfitIntelligenceScreen({super.key});

  @override
  ConsumerState<ProfitIntelligenceScreen> createState() =>
      _ProfitIntelligenceScreenState();
}

class _ProfitIntelligenceScreenState
    extends ConsumerState<ProfitIntelligenceScreen> {
  static const _seasons = ['Kharif', 'Rabi', 'Summer', 'Perennial'];
  static const _riskLevels = ['LOW', 'MEDIUM', 'HIGH'];

  SavedFarmProfile? _farm;
  bool _loadingFarm = true;
  String? _farmError;

  int? _selectedPlotId;
  String _season = 'Kharif';
  String _riskTolerance = 'MEDIUM';
  final _budgetController = TextEditingController();

  bool _predicting = false;
  String? _predictError;
  Map<String, dynamic>? _result;

  List<Map<String, dynamic>> _history = const [];
  bool _loadingHistory = false;

  @override
  void initState() {
    super.initState();
    _loadFarm();
    _loadHistory();
  }

  @override
  void dispose() {
    _budgetController.dispose();
    super.dispose();
  }

  Future<void> _loadFarm() async {
    try {
      final farm = await ref.read(decisionServiceProvider).getSavedFarmProfile();
      if (!mounted) return;
      setState(() {
        _farm = farm;
        _loadingFarm = false;
        if (farm.plots.isNotEmpty) {
          _selectedPlotId = farm.plots.first.id;
        }
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loadingFarm = false;
        _farmError = 'Could not load your saved farm profile: $e';
      });
    }
  }

  Future<void> _loadHistory() async {
    setState(() => _loadingHistory = true);
    try {
      final res = await ref.read(profitServiceProvider).listPredictions();
      if (!mounted) return;
      final rows = (res['predictions'] as List<dynamic>? ?? const [])
          .whereType<Map<String, dynamic>>()
          .toList();
      setState(() {
        _history = rows;
        _loadingHistory = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _loadingHistory = false);
    }
  }

  Future<void> _runPrediction() async {
    final farm = _farm;
    if (farm == null) return;

    final plot = farm.plots
        .where((p) => p.id == _selectedPlotId)
        .firstOrNull;
    final farmArea = plot?.acreage ?? farm.totalAcreage;
    if (farmArea == null || farmArea <= 0) {
      setState(() => _predictError =
          'Farm area is required. Save your farm profile with plot acreage first.');
      return;
    }

    final budgetText = _budgetController.text.trim();
    final budget = double.tryParse(budgetText);
    if (budgetText.isNotEmpty && (budget == null || budget < 0)) {
      setState(() => _predictError = 'Enter a valid budget amount in INR.');
      return;
    }

    setState(() {
      _predicting = true;
      _predictError = null;
      _result = null;
    });

    try {
      final body = <String, dynamic>{
        'state': farm.state,
        'district': farm.district,
        'taluk': farm.subDistrict,
        'village': farm.village,
        'latitude': plot?.latitude ?? farm.latitude,
        'longitude': plot?.longitude ?? farm.longitude,
        if (plot?.id != null) 'plot_id': plot!.id,
        'farm_area': farmArea,
        'area_unit': 'acres',
        'season': _season,
        'risk_tolerance': _riskTolerance,
        if (budget != null) 'budget_inr': budget,
      };
      final res = await ref.read(profitServiceProvider).predict(body);
      if (!mounted) return;
      setState(() {
        _result = res;
        _predicting = false;
      });
      _loadHistory();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _predicting = false;
        _predictError = 'Prediction failed: $e';
      });
    }
  }

  // ------------------------------------------------------------ build helpers

  String _inr(num? v) {
    if (v == null) return 'N/A';
    return '₹${v.toStringAsFixed(0)}';
  }

  String _pct(num? v) => v == null ? 'N/A' : '${v.toStringAsFixed(1)}%';

  Widget _sectionTitle(String text) {
    return Padding(
      padding: const EdgeInsets.only(top: 20, bottom: 8),
      child: Text(
        text,
        style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
      ),
    );
  }

  Widget _budgetBadge(String? status) {
    final (label, color) = switch (status) {
      'WITHIN_BUDGET' => ('Within budget', Colors.green.shade700),
      'EXCEEDS_BUDGET' => ('Exceeds budget', Colors.red.shade700),
      'COSTS_INCOMPLETE' => ('Costs incomplete', Colors.orange.shade800),
      _ => ('No budget set', Colors.grey.shade700),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withOpacity(0.12),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: color.withOpacity(0.4)),
      ),
      child: Text(label, style: TextStyle(fontSize: 11, color: color)),
    );
  }

  Widget _rankedCropCard(Map<String, dynamic> item, int rank) {
    final scenarios = item['scenarios'] as Map<String, dynamic>?;
    final cons = scenarios?['conservative'] as Map<String, dynamic>?;
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                CircleAvatar(
                  radius: 14,
                  backgroundColor: Colors.green.shade100,
                  child: Text('$rank',
                      style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '${item['crop_name'] ?? 'Crop'}',
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                ),
                _budgetBadge(item['budget_feasibility'] as String?),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 12,
              runSpacing: 4,
              children: [
                Text('Net profit: ${_inr((item['expected_net_profit_inr'] as num?)?.toDouble())}'),
                Text('ROI: ${_pct((item['roi_percentage'] as num?)?.toDouble())}'),
                Text('Yield: ${item['expected_yield_t_ha'] ?? 'N/A'} t/ha'),
                Text('Suitability: ${item['suitability_score'] ?? 'N/A'}/100'),
                Text('Confidence: ${item['confidence_level'] ?? 'N/A'}'),
              ],
            ),
            if (cons != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  'Conservative scenario: ${_inr((cons['net_profit_inr'] as num?)?.toDouble())}',
                  style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _recommendationChips(Map<String, dynamic> recs) {
    const labels = {
      'best_expected_profit': 'Best expected profit',
      'best_risk_adjusted': 'Best risk-adjusted',
      'lowest_investment': 'Lowest investment',
      'lowest_climate_risk': 'Lowest climate risk',
      'budget_compatible': 'Budget compatible',
      'high_upside': 'High upside',
    };
    final chips = <Widget>[];
    labels.forEach((key, label) {
      final entry = recs[key];
      if (entry is Map<String, dynamic> && entry['crop_name'] != null) {
        chips.add(Padding(
          padding: const EdgeInsets.only(right: 8, bottom: 8),
          child: Chip(
            avatar: const Icon(Icons.star, size: 16, color: Colors.amber),
            label: Text('$label: ${entry['crop_name']}',
                style: const TextStyle(fontSize: 12)),
            backgroundColor: Colors.green.shade50,
          ),
        ));
      }
    });
    if (chips.isEmpty) return const SizedBox.shrink();
    return Wrap(children: chips);
  }

  // -------------------------------------------------------------------- build

  @override
  Widget build(BuildContext context) {
    final farm = _farm;
    return Scaffold(
      appBar: AppBar(title: const Text('Profit Intelligence')),
      body: _loadingFarm
          ? const Center(child: CircularProgressIndicator())
          : farm == null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Text(
                      _farmError ??
                          'Save your farm profile first to run profit predictions.',
                      textAlign: TextAlign.center,
                    ),
                  ),
                )
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    _buildInputCard(farm),
                    if (_predictError != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: Text(_predictError!,
                            style: const TextStyle(color: Colors.red)),
                      ),
                    if (_result != null) _buildResult(_result!),
                    _sectionTitle('Prediction History'),
                    _buildHistory(),
                  ],
                ),
    );
  }

  Widget _buildInputCard(SavedFarmProfile farm) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${farm.district ?? ''}${farm.subDistrict != null ? ', ${farm.subDistrict}' : ''}'
                  .replaceFirst(RegExp('^,'), ''),
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),
            if (farm.plots.length > 1)
              DropdownButtonFormField<int>(
                initialValue: _selectedPlotId,
                decoration: const InputDecoration(
                  labelText: 'Plot',
                  border: OutlineInputBorder(),
                  isDense: true,
                ),
                items: farm.plots
                    .map((p) => DropdownMenuItem(
                          value: p.id,
                          child: Text('${p.plotName} (${p.acreage ?? '?'} ac)'),
                        ))
                    .toList(),
                onChanged: (v) => setState(() => _selectedPlotId = v),
              )
            else
              Text(
                'Area: ${farm.totalAcreage ?? '?'} acres (from saved farm profile)',
                style: const TextStyle(fontSize: 13),
              ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _season,
                    decoration: const InputDecoration(
                      labelText: 'Season',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                    items: _seasons
                        .map((s) => DropdownMenuItem(value: s, child: Text(s)))
                        .toList(),
                    onChanged: (v) => setState(() => _season = v ?? _season),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _riskTolerance,
                    decoration: const InputDecoration(
                      labelText: 'Risk tolerance',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                    items: _riskLevels
                        .map((s) => DropdownMenuItem(value: s, child: Text(s)))
                        .toList(),
                    onChanged: (v) =>
                        setState(() => _riskTolerance = v ?? _riskTolerance),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _budgetController,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Budget (₹, optional)',
                border: OutlineInputBorder(),
                isDense: true,
              ),
            ),
            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                onPressed: _predicting ? null : _runPrediction,
                icon: _predicting
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.analytics),
                label: Text(_predicting ? 'Analyzing…' : 'Predict Profit'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Mirrors the backend reliability bar: COMPLETE_COSTS coverage plus
  /// HIGH/MEDIUM confidence. Anything else is a directional partial estimate
  /// and must never be presented as a reliable winner.
  static bool _isReliableProjection(Map<String, dynamic> item) {
    return item['cost_coverage_status'] == 'COMPLETE_COSTS' &&
        const {'HIGH', 'MEDIUM'}.contains(item['confidence_level']);
  }

  Widget _partialEstimateCard(Map<String, dynamic> item, Map<String, dynamic>? meta) {
    final unknown = (meta?['unknown_cost_categories'] as List<dynamic>? ?? const [])
        .whereType<String>()
        .toList();
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 6),
      color: Colors.orange.shade50,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${item['crop_name'] ?? 'Crop'} — directional estimate only',
              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 6),
            Text(
              meta?['caveat'] as String? ??
                  'Incomplete cost evidence — profit excludes unverified cost categories.',
              style: TextStyle(fontSize: 12, color: Colors.orange.shade900),
            ),
            if (unknown.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  'Missing cost categories: ${unknown.join(', ')}',
                  style: TextStyle(fontSize: 12, color: Colors.orange.shade900),
                ),
              ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 12,
              runSpacing: 4,
              children: [
                Text('Net profit (partial): ${_inr((item['expected_net_profit_inr'] as num?)?.toDouble())}'),
                Text('ROI: ${_pct((item['roi_percentage'] as num?)?.toDouble())}'),
                Text('Confidence: ${item['confidence_level'] ?? 'N/A'}'),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildResult(Map<String, dynamic> res) {
    final comparison = res['comparison'] as Map<String, dynamic>? ?? {};
    final recs = res['recommendations'] as Map<String, dynamic>? ?? {};
    final rankedAll = (comparison['ranked_crops'] as List<dynamic>? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();
    final incomplete =
        (comparison['incomplete_or_excluded_crops'] as List<dynamic>? ?? const [])
            .length;
    final notRecommended =
        (recs['not_recommended'] as List<dynamic>? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();

    // Reliable projections always render above partial estimates, regardless
    // of raw profit ordering, so an understated-cost crop can never visually
    // outrank a verified one.
    final partialMetaByName = <String, Map<String, dynamic>>{};
    for (final p in (recs['partial_estimates'] as List<dynamic>? ?? const [])
        .whereType<Map<String, dynamic>>()) {
      final name = (p['crop_name'] as String? ?? '').toLowerCase();
      if (name.isNotEmpty) partialMetaByName[name] = p;
    }
    final reliable = rankedAll.where(_isReliableProjection).toList();
    final partial = rankedAll.where((i) => !_isReliableProjection(i)).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _sectionTitle('Recommendation'),
        _recommendationChips(recs),
        if ((recs['budget_note'] as String?) != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(recs['budget_note'] as String,
                style: const TextStyle(color: Colors.orange)),
          ),
        if ((recs['note'] as String?) != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(recs['note'] as String,
                style: TextStyle(fontSize: 13, color: Colors.orange.shade800)),
          ),
        if ((comparison['recommendation_summary'] as String?) != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(comparison['recommendation_summary'] as String,
                style: TextStyle(fontSize: 13, color: Colors.grey.shade800)),
          ),
        _sectionTitle('Ranked Crops (${reliable.length} reliable)'),
        if (reliable.isEmpty && partial.isEmpty)
          const Text('No crop had complete price, yield, and cost evidence.'),
        if (reliable.isEmpty && partial.isNotEmpty)
          const Padding(
            padding: EdgeInsets.only(bottom: 8),
            child: Text(
              'No crop met the reliability bar (all cost categories accounted '
              'for + HIGH/MEDIUM confidence). Figures below are directional '
              'estimates only — not reliable profit predictions.',
              style: TextStyle(fontSize: 13, color: Colors.orange),
            ),
          ),
        ...reliable.asMap().entries.map(
              (e) => _rankedCropCard(e.value, e.key + 1),
            ),
        if (partial.isNotEmpty) ...[
          _sectionTitle('Partial Estimates — Directional Only (${partial.length})'),
          ...partial.map(
            (p) => _partialEstimateCard(
              p,
              partialMetaByName[(p['crop_name'] as String? ?? '').toLowerCase()],
            ),
          ),
        ],
        if (incomplete > 0)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(
              '$incomplete crop(s) excluded — incomplete market/cost evidence.',
              style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
            ),
          ),
        if (notRecommended.isNotEmpty) ...[
          _sectionTitle('Not Recommended'),
          ...notRecommended.map(
            (n) => ListTile(
              dense: true,
              leading: const Icon(Icons.remove_circle_outline, color: Colors.red),
              title: Text('${n['crop_name'] ?? 'Crop'}'),
              subtitle: Text('${n['reason'] ?? ''}',
                  style: const TextStyle(fontSize: 12)),
            ),
          ),
        ],
        _sectionTitle('Notes'),
        Text(
          '${res['model_note'] ?? ''}\n\n${res['disclaimer'] ?? ''}',
          style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
        ),
      ],
    );
  }

  Widget _buildHistory() {
    if (_loadingHistory) {
      return const Padding(
        padding: EdgeInsets.all(16),
        child: Center(child: CircularProgressIndicator()),
      );
    }
    if (_history.isEmpty) {
      return const Text('No predictions yet.');
    }
    return Column(
      children: _history.map((p) {
        final date = (p['created_at'] as String?)?.split('T').first ?? '';
        return ListTile(
          dense: true,
          leading: const Icon(Icons.history),
          title: Text('${p['recommended_crop_name'] ?? 'Prediction #${p['id']}'}'),
          subtitle: Text(
            '$date • ${p['area_value'] ?? '?'} ${p['area_unit'] ?? ''} • ${p['season'] ?? ''}',
          ),
          trailing: Text(
            '₹${(p['budget_inr'] as num?)?.toStringAsFixed(0) ?? '-'}',
            style: const TextStyle(fontSize: 12),
          ),
        );
      }).toList(),
    );
  }
}

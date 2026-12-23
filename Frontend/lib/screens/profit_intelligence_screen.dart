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

  static String _defaultSeasonForDate(DateTime now) {
    // Kerala / South India rough agricultural calendar:
    // Jun-Sep: Kharif (Virippu), Oct-Feb: Rabi (Mundakan), Mar-May: Summer (Puncha)
    if (now.month >= 6 && now.month <= 9) return 'Kharif';
    if (now.month >= 3 && now.month <= 5) return 'Summer';
    return 'Rabi';
  }

  static String _formatArea(dynamic value) {
    final n = value is num ? value : num.tryParse(value?.toString() ?? '');
    if (n == null || !n.isFinite) return '?';
    return n.toStringAsFixed(2);
  }

  static String _titleCase(String value) {
    if (value.isEmpty) return value;
    return value[0].toUpperCase() + value.substring(1).toLowerCase();
  }

  int? _selectedPlotId;
  late String _season = _defaultSeasonForDate(DateTime.now());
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
          _selectedPlotId = farm.primaryPlot?.id ?? farm.plots.first.id;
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
    final farmArea = plot == null ? farm.totalAcreage : plot.planningAcres;
    if (farmArea == null || farmArea <= 0) {
      setState(() => _predictError =
          'Farm area is required. Save your farm profile with plot acreage first.');
      return;
    }

    final budgetText = _budgetController.text.trim();
    final budget = double.tryParse(budgetText);
    if (budgetText.isNotEmpty && (budget == null || !budget.isFinite || budget < 0)) {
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
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: color.withValues(alpha: 0.4)),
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
      appBar: AppBar(
        title: const Text('Profit Intelligence'),
        backgroundColor: const Color(0xFF163F26),
        foregroundColor: Colors.white,
      ),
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
                          child: Text('${p.plotName} (${_formatArea(p.acreage)} ac)'),
                        ))
                    .toList(),
                onChanged: (v) => setState(() => _selectedPlotId = v),
              )
            else
              Text(
                'Area: ${_formatArea(farm.totalAcreage)} acres (all ${farm.plots.length == 1 ? 'plot' : '${farm.plots.length} plots'})',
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
                        .map((s) => DropdownMenuItem(value: s, child: Text(_titleCase(s))))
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
          _noticeCard(
            icon: Icons.account_balance_wallet_outlined,
            text: recs['budget_note'] as String,
            bg: const Color(0xFFFFF8E1),
            border: const Color(0xFFFFE082),
            fg: const Color(0xFF8D5500),
          ),
        if ((recs['note'] as String?) != null)
          _noticeCard(
            icon: Icons.info_outline_rounded,
            text: recs['note'] as String,
            bg: const Color(0xFFFFF6EB),
            border: const Color(0xFFFFCC80),
            fg: const Color(0xFF9A4D00),
          ),
        if ((comparison['recommendation_summary'] as String?) != null)
          _noticeCard(
            icon: Icons.analytics_outlined,
            text: comparison['recommendation_summary'] as String,
            bg: const Color(0xFFF3F8F4),
            border: const Color(0xFFDCE9DF),
            fg: const Color(0xFF1A3A2A),
          ),
        _sectionTitle('Ranked Crops (${reliable.length} reliable)'),
        if (reliable.isEmpty && partial.isEmpty)
          _noticeCard(
            icon: Icons.hourglass_empty_rounded,
            text: 'No crop had complete price, yield, and cost evidence.',
            bg: const Color(0xFFF5F7F5),
            border: const Color(0xFFE0E6E1),
            fg: const Color(0xFF3C4D43),
          ),
        if (reliable.isEmpty && partial.isNotEmpty)
          _noticeCard(
            icon: Icons.warning_amber_rounded,
            text: 'No crop met the reliability bar (all cost categories accounted '
                'for + HIGH/MEDIUM confidence). Figures below are directional '
                'estimates only — not reliable profit predictions.',
            bg: const Color(0xFFFFF8E1),
            border: const Color(0xFFFFE082),
            fg: const Color(0xFF8D5500),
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
            child: _noticeCard(
              icon: Icons.filter_list_off_rounded,
              text: '$incomplete crop(s) excluded — incomplete market/cost evidence.',
              bg: const Color(0xFFF6F8F6),
              border: const Color(0xFFE0E6E1),
              fg: Colors.grey.shade700,
            ),
          ),
        if (notRecommended.isNotEmpty) ...[
          _sectionTitle('Not Recommended'),
          ...notRecommended.map(
            (n) => Container(
              margin: const EdgeInsets.only(bottom: 8),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: const Color(0xFFFFF5F4),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: const Color(0xFFFFD8D6)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.remove_circle_outline_rounded,
                      color: Color(0xFFC62828), size: 20),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${n['crop_name'] ?? 'Crop'}',
                          style: const TextStyle(
                            fontWeight: FontWeight.w700,
                            fontSize: 13.5,
                            color: Color(0xFF5D1212),
                          ),
                        ),
                        if ((n['reason'] as String?)?.isNotEmpty ?? false) ...[
                          const SizedBox(height: 2),
                          Text(
                            '${n['reason']}',
                            style: const TextStyle(
                                fontSize: 12, color: Color(0xFF7A2E2E)),
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
        if (((res['model_note'] as String?)?.isNotEmpty ?? false) ||
            ((res['disclaimer'] as String?)?.isNotEmpty ?? false)) ...[
          _sectionTitle('Notes'),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: const Color(0xFFF6F8F6),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: const Color(0xFFE0E6E1)),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.policy_outlined, size: 17, color: Colors.grey.shade700),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if ((res['model_note'] as String?)?.isNotEmpty ?? false)
                        Text(
                          res['model_note'] as String,
                          style: TextStyle(fontSize: 12, color: Colors.grey.shade800),
                        ),
                      if (((res['model_note'] as String?)?.isNotEmpty ?? false) &&
                          ((res['disclaimer'] as String?)?.isNotEmpty ?? false))
                        const SizedBox(height: 6),
                      if ((res['disclaimer'] as String?)?.isNotEmpty ?? false)
                        Text(
                          res['disclaimer'] as String,
                          style: TextStyle(
                              fontSize: 11.5,
                              color: Colors.grey.shade700,
                              fontStyle: FontStyle.italic),
                        ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }

  Widget _noticeCard({
    required IconData icon,
    required String text,
    required Color bg,
    required Color border,
    required Color fg,
  }) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: border),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 18, color: fg),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              text,
              style: TextStyle(fontSize: 12.5, color: fg, height: 1.35),
            ),
          ),
        ],
      ),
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
      return _noticeCard(
        icon: Icons.history_rounded,
        text: 'No predictions yet.',
        bg: const Color(0xFFF6F8F6),
        border: const Color(0xFFE0E6E1),
        fg: Colors.grey.shade700,
      );
    }
    return Column(
      children: _history.map((p) {
        final date = (p['created_at'] as String?)?.split('T').first ?? '';
        return Container(
          margin: const EdgeInsets.only(bottom: 8),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: const Color(0xFFDCE9DF)),
          ),
          child: ListTile(
            dense: true,
            leading: Container(
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                color: const Color(0xFFE8F5E9),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.history_rounded,
                  size: 18, color: Color(0xFF1B5E20)),
            ),
            title: Text(
              '${p['recommended_crop_name'] ?? 'Prediction #${p['id']}'}',
              style: const TextStyle(
                fontWeight: FontWeight.w700,
                color: Color(0xFF12251D),
              ),
            ),
            subtitle: Text(
              '$date • ${_formatArea(p['area_value'])} ${p['area_unit'] ?? ''} • ${p['season'] ?? ''}',
              style: const TextStyle(fontSize: 12),
            ),
            trailing: Container(
              padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
              decoration: BoxDecoration(
                color: const Color(0xFFF3F8F4),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: const Color(0xFFDCE9DF)),
              ),
              child: Text(
                (p['budget_inr'] as num?) != null
                    ? '₹${(p['budget_inr'] as num).toStringAsFixed(0)}'
                    : 'No budget',
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: Color(0xFF1B5E20),
                ),
              ),
            ),
          ),
        );
      }).toList(),
    );
  }
}

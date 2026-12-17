import 'package:flutter/material.dart';
import '../utils/date_time_utils.dart';

/// Keep evidence attached to its crop, including when the dashboard is offline.
class DecisionEvidence extends StatelessWidget {
  const DecisionEvidence({
    super.key,
    this.status = const {},
    this.price = const {},
    this.malayalam = false,
  });

  final Map status;
  final Map price;
  final bool malayalam;

  @override
  Widget build(BuildContext context) {
    String label(String en, String ml) => malayalam ? ml : en;
    String readable(Object? value) => value.toString().replaceAll('_', ' ');
    String time(Object value) {
      final raw = value.toString();
      final stamp = tryParseTimestamp(value);
      if (stamp == null || !raw.contains('T')) return raw;
      return stamp.toLocal().toString().substring(0, 16);
    }

    final lines = <Widget>[];
    void line(String heading, Object? value, {bool warning = false}) {
      if (value == null || value.toString().trim().isEmpty) return;
      lines.add(Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Text.rich(TextSpan(
          style: TextStyle(
              color:
                  warning ? const Color(0xff863b03) : const Color(0xff143927),
              fontSize: 13),
          children: [
            TextSpan(
                text: '$heading  ',
                style: const TextStyle(fontWeight: FontWeight.bold)),
            TextSpan(text: value.toString()),
          ],
        )),
      ));
    }

    final soil = status['soil'];
    if (soil is Map) {
      final kind = soil['source_classification'] ??
          soil['provenance'] ??
          soil['evidence_type'];
      final estimated = kind.toString().contains('ESTIMATE') ||
          soil['data_quality'] == 'ESTIMATED';
      line(
          estimated
              ? label('Estimated soil', 'മണ്ണിന്റെ ഏകദേശ വിവരം')
              : label('Soil', 'മണ്ണ്'),
          [
            if (kind != null) readable(kind),
            if (soil['source'] != null && soil['source'] != kind) soil['source']
          ].join(' · '));
      final measured =
          soil['measurement_or_publication_date'] ?? soil['observation_date'];
      if (measured != null) {
        line(label('Soil data date', 'മണ്ണ് വിവര തീയതി'), time(measured));
      }
    }
    final market = status['market'];
    if (market is Map && market['last_updated_at'] != null) {
      line(label('Market updated', 'വിപണി പുതുക്കിയത്'),
          time(market['last_updated_at']));
    }
    final weather = status['weather'];
    if (weather is Map && weather['last_updated_at'] != null) {
      line(label('Weather updated', 'കാലാവസ്ഥ പുതുക്കിയത്'),
          time(weather['last_updated_at']));
    }
    final source = price['price_source_type'];
    final forecast = source == 'VALIDATED_FORECAST' &&
        (price['forecast_verified'] == true ||
            price['forecast_status'] == 'VALIDATED_FORECAST');
    final observed =
        source == 'LATEST_OBSERVED' || source == 'OBSERVED_WITH_HISTORY';
    final provided = source == 'FARMER_PROVIDED';
    if (forecast || observed || provided) {
      final amount = price['expected_price_inr_per_tonne'];
      final heading = forecast
          ? label('Forecast price', 'വില പ്രവചനം')
          : observed
              ? label('Observed price', 'രേഖപ്പെടുത്തിയ വില')
              : label('Farmer price', 'കർഷകൻ നൽകിയ വില');
      line(
          heading,
          [
            if (amount is num) '₹$amount/${label("tonne", "ടൺ")}',
            if (price['price_source'] != null) price['price_source']
          ].join(' · '));
      if (price['price_observation_date'] != null) {
        line(
            forecast
                ? label('Forecast origin', 'പ്രവചന തീയതി')
                : label('Price date', 'വില തീയതി'),
            price['price_observation_date']);
      }
    }
    if (forecast) {
      final low = price['price_lower_inr_per_tonne'];
      final high = price['price_upper_inr_per_tonne'];
      if (low is num && high is num && low <= high) {
        line(label('Prediction interval', 'പ്രവചന പരിധി'),
            '₹$low–₹$high/${label("tonne", "ടൺ")}');
      }
      line(label('Target date', 'ലക്ഷ്യ തീയതി'), price['price_target_date']);
      line(label('Price model', 'വില മോഡൽ'),
          price['forecast_model'] ?? price['forecast_model_version']);
    }
    line(label('Yield model', 'വിളവ് മോഡൽ'), price['yield_model_version']);
    final coverage = price['evidence_coverage_pct'];
    if (coverage is num) {
      line(label('Evidence coverage', 'വിവര ലഭ്യത'),
          '${coverage.toStringAsFixed(1)}%');
    }
    final warning = label('Warning', 'മുന്നറിയിപ്പ്');
    if (price['price_is_stale'] == true) {
      line(warning, label('Price data is stale', 'വില വിവരം പഴയതാണ്'),
          warning: true);
    }

    String gateStatusLabel(Object? value) {
      switch (value) {
        case 'BLOCKED':
          return label('financial checks not met', 'സാമ്പത്തിക പരിശോധനകൾ പൂർത്തിയായിട്ടില്ല');
        case 'BUDGET_CONSTRAINED':
          return label('does not fit the entered budget', 'നൽകിയ ബജറ്റിൽ പൊരുത്തപ്പെടുന്നില്ല');
        case 'NOT_EVALUATED':
          return label('profit not evaluated', 'ലാഭം വിലയിരുത്തിയിട്ടില്ല');
        default:
          return readable(value);
      }
    }

    String gateEvidenceLabel(Object? value) {
      final key = value.toString();
      if (malayalam) {
        switch (key) {
          case 'agronomic_evidence':
            return 'കൃഷി വിവരങ്ങൾ';
          case 'crop_feasibility':
            return 'വിളയുടെ കൃഷിയോഗ്യത';
          case 'evidence_coverage':
            return 'ആവശ്യമായ തെളിവുകൾ';
          case 'cost_coverage':
            return 'പൂർണ്ണ കൃഷിച്ചെലവ് വിവരങ്ങൾ';
          case 'financial_data':
            return 'സമ്പൂർണ്ണ സാമ്പത്തിക വിവരങ്ങൾ';
          case 'price_forecast':
            return 'അംഗീകരിച്ച വില പ്രവചനം';
          case 'yield_forecast':
            return 'പരിശോധിച്ച വിളവ് മാതൃക';
          case 'positive_net_return':
            return 'പോസിറ്റീവ് അറ്റാദായം';
          case 'downside_scenario':
            return 'പ്രതികൂല സാഹചര്യത്തിലെ കണക്ക്';
          case 'investment_requirement':
            return 'ആവശ്യമായ നിക്ഷേപ തുക';
          case 'budget_match':
            return 'ബജറ്റിനുള്ളിലെ കണക്ക്';
          case 'financial_evaluation_unavailable':
            return 'സാമ്പത്തിക വിലയിരുത്തൽ ലഭ്യമല്ല';
          case 'primary_ranking':
            return 'പ്രധാന റാങ്കിംഗ് പരിശോധന';
          default:
            return readable(value);
        }
      }
      switch (key) {
        case 'agronomic_evidence':
          return 'agronomic evidence';
        case 'crop_feasibility':
          return 'crop feasibility';
        case 'evidence_coverage':
          return 'sufficient evidence coverage';
        case 'cost_coverage':
          return 'complete cultivation costs';
        case 'financial_data':
          return 'complete financial data';
        case 'price_forecast':
          return 'promoted, validated price forecast';
        case 'yield_forecast':
          return 'ML-validated yield model';
        case 'positive_net_return':
          return 'positive net return';
        case 'downside_scenario':
          return 'conservative downside scenario';
        case 'investment_requirement':
          return 'known investment requirement';
        case 'budget_match':
          return 'a budget-compatible scenario';
        case 'financial_evaluation_unavailable':
          return 'financial evaluation unavailable';
        case 'primary_ranking':
          return 'primary ranking requirements';
        default:
          return readable(value);
      }
    }

    final rawGateResults = status['crop_financial_gate_results'];
    if (rawGateResults is List) {
      final unverifiedGates = rawGateResults
          .whereType<Map>()
          .where((result) => result['status'] != 'FINANCIAL_CHECKS_PASSED')
          .toList();
      for (final result in unverifiedGates.take(4)) {
        final crop = (result['crop_name'] ?? result['crop_id'] ?? '').toString();
        if (crop.trim().isEmpty) continue;
        final blockers = result['blocking_evidence'];
        final blockerText = blockers is List
            ? blockers.map(gateEvidenceLabel).toSet().join(' · ')
            : '';
        final explanations = result['explanation'];
        final explanationText = explanations is List
            ? explanations.take(2).map(readable).join(' · ')
            : '';
        line(
          crop,
          [
            gateStatusLabel(result['status']),
            if (blockerText.isNotEmpty) blockerText,
            if (explanationText.isNotEmpty) explanationText,
          ].join(' — '),
          warning: true,
        );
      }
      if (unverifiedGates.length > 4) {
        line(
          label('More crops', 'മറ്റു വിളകൾ'),
          label('${unverifiedGates.length - 4} more not financially verified',
              '${unverifiedGates.length - 4} വിളകൾക്ക് സാമ്പത്തിക സ്ഥിരീകരണം ലഭിച്ചിട്ടില്ല'),
          warning: true,
        );
      }
    }

    final hasStructuredGaps = status.containsKey('agronomic_missing_evidence') ||
        status.containsKey('financial_missing_evidence') ||
        status.containsKey('non_blocking_evidence') ||
        status.containsKey('blocking_missing_evidence');
    if (hasStructuredGaps) {
      final agronomic = status['agronomic_missing_evidence'];
      final blocking = status['blocking_missing_evidence'];
      final contextOnly = blocking is List
          ? blocking.where((item) => agronomic is! List || !agronomic.contains(item)).toList()
          : const [];
      void gapLine(String key, String en, String ml) {
        final items = status[key];
        if (items is List && items.isNotEmpty) {
          line(label(en, ml), items.map(readable).join(' · '), warning: true);
        }
      }

      if (contextOnly.isNotEmpty) {
        line(label('Farm details needed', 'കൃഷിയിട വിവരം ആവശ്യമാണ്'),
            contextOnly.map(readable).join(' · '), warning: true);
      }
      gapLine('agronomic_missing_evidence', 'Agronomy checks', 'കൃഷി പരിശോധനകൾ');
      gapLine('financial_missing_evidence', 'Profit checks', 'ലാഭ കണക്കിനുള്ള പരിശോധനകൾ');
      gapLine('non_blocking_evidence', 'Market or fuel context unavailable', 'വിപണി / ഇന്ധന വിവരം ലഭ്യമല്ല');
    } else {
      final items = status['missing_evidence'];
      if (items is List && items.isNotEmpty) {
        line(label('Missing data', 'ലഭ്യമല്ലാത്ത വിവരം'),
            items.map(readable).join(' · '), warning: true);
      }
    }
    final staleWarnings = status['stale_warnings'];
    if (staleWarnings is List && staleWarnings.isNotEmpty) {
      line(warning, staleWarnings.map(readable).join(' · '), warning: true);
    }
    if (lines.isEmpty) return const SizedBox.shrink();
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: 8),
      decoration: BoxDecoration(
          color: const Color(0xffedf6ee),
          borderRadius: BorderRadius.circular(12)),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      child:
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: lines),
    );
  }
}

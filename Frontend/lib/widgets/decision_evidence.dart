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

    String gateStatusLabel(Object? value) => switch (value) {
          'BLOCKED' => label('We can’t confirm profit yet.', 'ലാഭം ഇപ്പോൾ ഉറപ്പാക്കാനാവില്ല.'),
          'BUDGET_CONSTRAINED' => label('We can’t confirm this fits your budget.', 'ഈ ബജറ്റിൽ കൃഷി ചെയ്യാനാകുമോ എന്ന് ഉറപ്പില്ല.'),
          'NOT_EVALUATED' => label('Profit has not been estimated.', 'ലാഭം കണക്കാക്കിയിട്ടില്ല.'),
          _ => readable(value),
        };

    String gateEvidenceLabel(Object? value) => switch (value) {
          'agronomic_evidence' => label('Check local growing conditions', 'പ്രദേശത്തെ കൃഷിസാഹചര്യം പരിശോധിക്കുക'),
          'crop_feasibility' => label('Check if this crop suits your plot', 'വിള ഈ കൃഷിയിടത്തിന് യോജിക്കുമോ എന്ന് നോക്കുക'),
          'evidence_coverage' => label('More reliable information needed', 'വിശ്വസനീയമായ വിവരങ്ങൾ കൂടി വേണം'),
          'cost_coverage' => label('Check all growing costs', 'കൃഷിച്ചെലവുകൾ എല്ലാം പരിശോധിക്കുക'),
          'financial_data' => label('Check costs and expected sales', 'ചെലവും പ്രതീക്ഷിക്കുന്ന വിൽപ്പനത്തുകയും പരിശോധിക്കുക'),
          'price_forecast' => label('No verified price forecast ready to use', 'പരിശോധിച്ച് ഉപയോഗിക്കാൻ അംഗീകരിച്ച വില പ്രവചനം ലഭ്യമല്ല'),
          'yield_forecast' => label('No verified harvest estimate', 'പരിശോധിച്ച വിളവിന്റെ കണക്ക് ലഭ്യമല്ല'),
          'positive_net_return' => label('We can’t confirm a profit after costs', 'ചെലവ് കഴിഞ്ഞ് ലാഭം ഉണ്ടാകുമെന്ന് ഉറപ്പില്ല'),
          'downside_scenario' => label('No estimate for a weaker season', 'പ്രതികൂല സാഹചര്യത്തിലെ കണക്ക് ലഭ്യമല്ല'),
          'investment_requirement' => label('Check how much money you need to grow this crop', 'കൃഷിക്ക് എത്ര പണം വേണമെന്ന് പരിശോധിക്കുക'),
          'budget_match' => label('Check the cost against your budget', 'ചെലവ് ബജറ്റിൽ ഒതുങ്ങുമോ എന്ന് നോക്കുക'),
          'financial_evaluation_unavailable' => label('Profit estimate unavailable', 'ലാഭക്കണക്ക് ലഭ്യമല്ല'),
          'primary_ranking' => label('We couldn’t rank this crop', 'ഈ വിളയെ മറ്റു വിളകളുമായി താരതമ്യം ചെയ്യാനായില്ല'),
          'soil_ph' => label('Check soil pH', 'മണ്ണിന്റെ pH പരിശോധിക്കുക'),
          'clay' => label('Clay content', 'കളിമണ്ണിന്റെ അളവ്'),
          'organic_carbon' => label('Soil organic carbon', 'മണ്ണിലെ ജൈവ കാർബൺ'),
          'temperature' => label('Air temperature', 'അന്തരീക്ഷ താപനില'),
          'moisture' => label('Soil moisture', 'മണ്ണിലെ ഈർപ്പം'),
          'et0' => label('Estimated water loss (ET₀)', 'ജലനഷ്ടത്തിന്റെ കണക്ക് (ET₀)'),
          'omc_source' => label('Official fuel price source', 'ഔദ്യോഗിക ഇന്ധനവില വിവരം'),
          'agmarknet' => label('Current market quotes', 'ഇന്നത്തെ വിപണി വില'),
          _ => readable(value),
        };

    final gaps = status['agronomic_missing_evidence'];
    final shared = gaps is List ? gaps.whereType<String>().toSet() : <String>{};
    if (shared.any(const {'soil_ph', 'clay', 'organic_carbon'}.contains)) {
      line(label('Next step', 'അടുത്ത പടി'), label(
          'Say “check my soil”. If details are still missing, ask your local farm office for a soil test.',
          '“മണ്ണ് പരിശോധിക്കൂ” എന്ന് പറയൂ. വിവരം കിട്ടിയില്ലെങ്കിൽ മണ്ണ് പരിശോധിക്കാൻ കൃഷിഭവനിൽ സഹായം ചോദിക്കൂ.'));
    }
    final telemetry = status['telemetry'];
    final screeningWeather = telemetry is Map ? telemetry['open_meteo'] : null;
    if (screeningWeather is Map && screeningWeather['is_climatology_fallback'] == true) {
      line(warning, label('Weather uses long-term averages, not current field readings.',
          'കാലാവസ്ഥയ്ക്ക് ദീർഘകാല ശരാശരിയാണ് ഉപയോഗിച്ചത്. ഇത് ഇപ്പോഴത്തെ അളവല്ല.'), warning: true);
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
            ? blockers.where((key) => !shared.contains(key)).map(gateEvidenceLabel).toSet().join(' · ')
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
          label('${unverifiedGates.length - 4} more without confirmed profit estimates',
              '${unverifiedGates.length - 4} വിളകൾക്ക് ലാഭക്കണക്ക് ഉറപ്പിച്ചിട്ടില്ല'),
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
          line(label(en, ml), items.map(gateEvidenceLabel).join(' · '), warning: true);
        }
      }

      if (contextOnly.isNotEmpty) {
        line(label('Farm details needed', 'കൃഷിയിട വിവരം ആവശ്യമാണ്'),
            contextOnly.map(readable).join(' · '), warning: true);
      }
      gapLine('agronomic_missing_evidence', 'Growing conditions', 'കൃഷിസാഹചര്യം');
      gapLine('financial_missing_evidence', 'Profit checks', 'ലാഭ കണക്കിനുള്ള പരിശോധനകൾ');
      gapLine('non_blocking_evidence', 'Market or fuel context unavailable', 'വിപണി / ഇന്ധന വിവരം ലഭ്യമല്ല');
    } else {
      final items = status['missing_evidence'];
      if (items is List && items.isNotEmpty) {
        line(label('Missing data', 'ലഭ്യമല്ലാത്ത വിവരം'),
            items.map(gateEvidenceLabel).join(' · '), warning: true);
      }
    }
    final staleWarnings = status['stale_warnings'];
    if (staleWarnings is List && staleWarnings.isNotEmpty) {
      const prefix = 'Income prediction withheld. Blocking evidence missing:';
      final warnings = staleWarnings.map(readable).where((message) =>
          !message.startsWith(prefix) || !message.substring(prefix.length)
              .replaceFirst(RegExp(r'\.$'), '').split(',')
              .every((key) => shared.map(readable).contains(key.trim())));
      line(warning, warnings.toSet().join(' · '), warning: true);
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

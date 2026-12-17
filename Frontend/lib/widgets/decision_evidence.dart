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
    for (final key in ['missing_evidence', 'stale_warnings']) {
      final items = status[key];
      if (items is List && items.isNotEmpty) {
        line(
            key == 'missing_evidence'
                ? label('Missing data', 'ലഭ്യമല്ലാത്ത വിവരം')
                : warning,
            items.map(readable).join(' · '),
            warning: true);
      }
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

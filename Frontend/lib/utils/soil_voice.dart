/// Spoken guidance uses the same evidence as the selected plot's crop cards.
class SoilVoice {
  static bool requested(String phrase) {
    final words = phrase.toLowerCase().replaceAll(RegExp(r'[.!?,]'), '').trim();
    return const {
      'check my soil',
      'check soil',
      'check the soil',
      'check my soil again',
      'check soil again',
      'how is my soil',
      'my soil',
      'soil check',
      'മണ്ണ് പരിശോധിക്കൂ',
      'മണ്ണ് പരിശോധിക്കുക',
      'മണ്ണ് നോക്കൂ',
      'എന്റെ മണ്ണ് പരിശോധിക്കൂ',
      'എന്റെ മണ്ണ് എങ്ങനെയുണ്ട്',
      'മണ്ണ് വീണ്ടും പരിശോധിക്കൂ',
      'മണ്ണു പരിശോധിക്കൂ',
    }.contains(words.replaceAll(RegExp(r'\s+'), ' '));
  }

  static bool missing(Map status) {
    final gaps = <String>{
      for (final key in [
        'agronomic_missing_evidence',
        'blocking_missing_evidence',
        'missing_evidence'
      ])
        if (status[key] is List) ...(status[key] as List).whereType<String>(),
    };
    return !gaps.any(const {'location', 'plot_selection'}.contains) &&
        gaps.any(const {'soil_ph', 'clay', 'organic_carbon'}.contains);
  }

  static String message(Map status, bool ml, {bool failed = false}) {
    if (failed || status['cache_expired'] == true) {
      return ml
          ? 'ഇപ്പോൾ മണ്ണിന്റെ വിവരം പരിശോധിക്കാനായില്ല. ഇന്റർനെറ്റ് കിട്ടുമ്പോൾ വീണ്ടും ശ്രമിക്കാം.'
          : 'I couldn’t check the soil just now. Try again when you have a connection.';
    }
    if (missing(status)) {
      return ml
          ? 'ഈ സ്ഥലത്തെ മണ്ണിനെക്കുറിച്ച് മുഴുവൻ വിവരവും കിട്ടിയില്ല. ഒന്നും ടൈപ്പ് ചെയ്യേണ്ട. മണ്ണ് പരിശോധിക്കാൻ കൃഷി ഭവനിൽ സഹായം ചോദിക്കാം.'
          : 'Some soil details are missing for this field. You don’t need to type anything. Ask the local farm office for help testing the soil.';
    }
    final telemetry = status['telemetry'];
    final sources =
        telemetry is Map ? telemetry['screening_soil_sources'] : null;
    final lab = sources is Map && sources.values.contains('FARMER_LABORATORY');
    final grid = telemetry is Map ? telemetry['soilgrids'] : null;
    if (lab) {
      return ml
          ? 'ഈ സ്ഥലത്തെ മണ്ണ് പരിശോധനാ ഫലം വിളകൾ പരിശോധിക്കാൻ ഉപയോഗിച്ചു.'
          : 'I used your soil test to check crops for this field.';
    }
    if (grid is Map && grid['ph_level'] is num) {
      return ml
          ? 'മണ്ണിന്റെ ഭൂപടത്തിൽ നിന്ന് ഏകദേശ വിവരം കിട്ടി. നിങ്ങളുടെ കൃഷിയിടത്തിൽ വ്യത്യാസം വരാം.'
          : 'I found a soil map estimate. The soil in your field may be different.';
    }
    return ml
        ? 'ഈ സ്ഥലത്തെ മണ്ണിന്റെ വിവരം ഉറപ്പാക്കാനായില്ല.'
        : 'I couldn’t confirm the soil details for this field.';
  }
}

import 'dart:math' as math;

enum FarmIntent {
  cash,
  transport,
  downside,
  livelihood,
  recovery,
  uncertainty,
  switchCrop,
  other
}

// Small, supervised nearest-neighbour model. These are authored examples,
// not farmer recordings. Each language shares the same intent labels.
const _training = {
  FarmIntent.cash: [
    "money is tight this season",
    "i don't have enough to start",
    "i can't afford all this",
    "there's hardly any money in my pocket",
    "will my savings be enough",
    "will i need to borrow",
    "i only have a little money left",
    "i have very little cash",
    "i'm short of money",
    "i can't spend that much",
    "how can i manage with what i have",
    "കയ്യിൽ പൈസ കുറവാണ്",
    "എന്റെ കൈയിൽ അത്രയും പണമില്ല",
    "ഇത്രയും കാശ് എവിടുന്ന് കിട്ടും",
    "കടം വാങ്ങേണ്ടി വരുമോ",
    "കാശ് തികയുമോ എന്ന പേടിയാണ്",
    "ഇത്രയും മുടക്കാൻ പറ്റില്ല",
    "പൈസ ഒന്നും ഇല്ല",
    "kayyil paisa kuravaanu",
    "athrayum cash illa",
    "kash thikayumo",
    "ente kayyil athrayum paisa illa"
  ],
  FarmIntent.transport: [
    "after paying the driver what will be left",
    "the lorry takes most of my money",
    "getting it to market costs a lot",
    "diesel and wages eat up everything",
    "what about the truck fare",
    "the driver wants more this time",
    "the market is so far away",
    "വണ്ടിക്കാരന് കൊടുത്താൽ പിന്നെ എന്ത് ബാക്കി",
    "ചന്തയിൽ എത്തിക്കാൻ തന്നെ ഒരുപാട് പോകും",
    "കൂലിയും വണ്ടിയും കഴിഞ്ഞാൽ എന്ത് കിട്ടും",
    "വണ്ടിക്കൂലി കൊടുത്താൽ പിന്നെന്താ",
    "പെട്രോളിനും ഡ്രൈവർക്കും കൊടുക്കണ്ടേ",
    "vandi kooli kazhinjal enthu baaki",
    "driverinu koduthal enthu kittum"
  ],
  FarmIntent.downside: [
    "i'm scared the market will crash again",
    "what if the traders pay less",
    "last time buyers offered next to nothing",
    "what if prices collapse",
    "i worry the price won't hold",
    "the rate could go down again",
    "the buyers may cheat me on price",
    "what if the market goes down",
    "കഴിഞ്ഞ തവണ വില ഇടിഞ്ഞു",
    "ഇനിയും വില താഴുമോ എന്ന് പേടിയാണ്",
    "വില കിട്ടിയില്ലെങ്കിൽ എന്തു ചെയ്യും",
    "ചന്തയിൽ വിലയില്ലാതായാൽ",
    "വ്യാപാരി കുറഞ്ഞ വില പറഞ്ഞാൽ",
    "vila kuranjalo",
    "poya thavana vila idinju",
    "rate kuranjal enthu cheyyum"
  ],
  FarmIntent.livelihood: [
    "what will i take home",
    "what's left for my family",
    "will anything be left in my pocket",
    "how much is actually mine",
    "after all that what do i get",
    "how much will be left at the end",
    "എല്ലാം കഴിഞ്ഞ് എനിക്ക് എന്ത് കിട്ടും",
    "വീട്ടിലേക്ക് എന്ത് കൊണ്ടുപോകാൻ പറ്റും",
    "ഒടുവിൽ കൈയിൽ എന്ത് ബാക്കിയാകും",
    "എനിക്ക് വല്ലതും മിച്ചം വരുമോ",
    "ellam kazhinju enthu kittum",
    "kayil enthu baaki varum"
  ],
  FarmIntent.recovery: [
    "will i at least get my money back",
    "how low can i sell without losing money",
    "can i recover what i put in",
    "what must the buyer pay to cover my expenses",
    "മുടക്കിയ കാശെങ്കിലും തിരിച്ചു കിട്ടുമോ",
    "മുതൽ എങ്കിലും തിരിച്ചു കിട്ടണം",
    "നഷ്ടം വരാതിരിക്കാൻ എത്ര വേണം",
    "mudakkiya paisa thirichu kittumo",
    "muthal kittumo"
  ],
  FarmIntent.uncertainty: [
    "i can't go through another loss",
    "i'm afraid of losing everything",
    "i lost everything last year",
    "i am worried",
    "i am scared",
    "i don't know what to do",
    "i am under a lot of pressure",
    "my family depends on this",
    "i can't sleep thinking about it",
    "i cannot take another risk",
    "കഴിഞ്ഞ തവണ എല്ലാം നഷ്ടപ്പെട്ടു",
    "എനിക്ക് നല്ല പേടിയുണ്ട്",
    "ഇനി ഒരു നഷ്ടം താങ്ങാൻ പറ്റില്ല",
    "എന്താ ചെയ്യേണ്ടത് എന്നറിയില്ല",
    "ആകെ വിഷമത്തിലാണ്",
    "എന്റെ കുടുംബം ഇതിനെ ആശ്രയിച്ചാണ്",
    "enikku pedi aanu",
    "ini oru nashtam thangan pattilla",
    "enthu cheyyanam ennariyilla"
  ],
  FarmIntent.switchCrop: [
    "can we try something else",
    "is there a cheaper option",
    "what else can i grow",
    "this crop isn't for me",
    "any safer alternative",
    "വേറെ എന്തെങ്കിലും നോക്കിയാലോ",
    "വേറെ എന്ത് നടാം",
    "ചെലവ് കുറഞ്ഞ വേറെ വിള",
    "vere enthenkilum nokkiyalo"
  ],
  FarmIntent.other: [
    "what about rain tomorrow",
    "will my soil be suitable",
    "how can i control pests",
    "why are the leaves yellow",
    "how much fertilizer",
    "i am not worried",
    "there is no problem",
    "മഴ പെയ്യുമോ",
    "ഇല മഞ്ഞയായി",
    "വളം എത്ര വേണം",
    "പേടിയില്ല"
  ]
};

class FarmIntentModel {
  static final instance = FarmIntentModel._();
  final _idf = <String, double>{};
  final _samples = <(FarmIntent, Map<String, double>)>[];
  Set<String> _features(String text) {
    final words = text
        .toLowerCase()
        .replaceAll(RegExp(r"[^a-zഅ-ൿ]+"), ' ')
        .trim()
        .split(' ');
    final result = <String>{};
    for (final word in words.where((w) => w.length >= 3)) {
      final padded = '^$word~';
      for (var i = 0; i + 3 <= padded.length; i++) {
        result.add(padded.substring(i, i + 3));
      }
      result.add('=$word');
    }
    return result;
  }

  FarmIntentModel._() {
    final docs = [
      for (final group in _training.entries)
        for (final text in group.value) (group.key, _features(text))
    ];
    for (final doc in docs) {
      for (final term in doc.$2) {
        _idf[term] = (_idf[term] ?? 0) + 1;
      }
    }
    _idf.updateAll((_, count) => 1 + math.log((docs.length + 1) / (1 + count)));
    for (final doc in docs) {
      _samples.add((doc.$1, _vector(doc.$2)));
    }
  }
  Map<String, double> _vector(Set<String> features) {
    final weights = {for (final term in features) term: _idf[term] ?? 4.0};
    final norm =
        math.sqrt(weights.values.fold<double>(0, (sum, v) => sum + v * v));
    if (norm > 0) weights.updateAll((_, v) => v / norm);
    return weights;
  }

  FarmIntent classify(String text) {
    if (text.length > 500) return FarmIntent.other;
    final query = _vector(_features(text));
    if (query.length < 6) return FarmIntent.other;
    final scores = <FarmIntent, double>{};
    for (final sample in _samples) {
      var similarity = 0.0;
      sample.$2
          .forEach((term, weight) => similarity += weight * (query[term] ?? 0));
      scores[sample.$1] = math.max(scores[sample.$1] ?? 0.0, similarity);
    }
    final sorted = scores.entries.toList()
      ..sort((a, b) => b.value.compareTo(a.value));
    if (sorted.first.value < 0.39 ||
        sorted.first.value - sorted[1].value < 0.055) {
      return FarmIntent.other;
    }
    return sorted.first.key;
  }
}

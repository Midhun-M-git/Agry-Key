import '../services/planting_cycle.dart';
import 'federated_model.dart';

enum ExtraKind { leaves, stems, straw, riceFish }

enum ExtraResult { gain, loss, noBuyer }

/// One editable observation per India day, scoped by owner, plot and product.
/// A missing report is neither a success nor a failure.
class ExtraHistory {
  final Map<String, String> days;
  final String today;
  ExtraHistory._(this.days, this.today);
  factory ExtraHistory.read(Map? record, DateTime now) {
    final local = now.toUtc().add(const Duration(hours: 5, minutes: 30));
    final day = local.toIso8601String().substring(0, 10);
    final first = local
        .subtract(const Duration(days: 364))
        .toIso8601String()
        .substring(0, 10);
    final valid = <String, String>{};
    if (record != null) {
      for (final entry in record.entries) {
        final key = entry.key;
        if (key is! String ||
            key.length != 10 ||
            key.compareTo(day) > 0 ||
            key.compareTo(first) < 0 ||
            DateTime.tryParse(key)?.toIso8601String().split('T').first != key ||
            !ExtraResult.values.any((v) => v.name == entry.value)) {
          continue;
        }
        valid[key] = entry.value;
      }
    }
    return ExtraHistory._(valid, day);
  }
  Map<String, String> update(ExtraResult? outcome) {
    final next = {...days};
    if (outcome == null) {
      next.remove(today);
    } else {
      next[today] = outcome.name;
    }
    return next;
  }

  int get gains => days.values.where((v) => v == ExtraResult.gain.name).length;
  // Beta(1,1) smoothing orders checks only. Never price a crop or forecast
  // a return from self-reported outcomes.
  double get score => (gains + 1) / (days.length + 2);
}

class ExtraIdea {
  final ExtraKind kind;
  final String name, action, reason, costs, source;
  final bool blocked;
  final int? districtSignal;
  final ExtraHistory history;
  const ExtraIdea(this.kind, this.name, this.action, this.reason, this.costs,
      this.source, this.history,
      {this.blocked = false, this.districtSignal});
  bool get byLeaf => kind == ExtraKind.leaves;
  String explanation(bool ml) {
    final n = history.days.length;
    if (n == 0) return reason;
    final good = history.gains;
    final missing =
        history.days.values.where((v) => v == ExtraResult.noBuyer.name).length;
    return [
      reason,
      ml
          ? 'ഈ സ്ഥലത്തെ $n ദിവസത്തെ രേഖയിൽ $good ദിവസം മിച്ചം, $missing ദിവസം വാങ്ങാൻ ആളില്ല, ${n - good - missing} ദിവസം നഷ്ടം.'
          : 'Your records here over $n days show $good with a gain, $missing without a buyer and ${n - good - missing} with a loss.'
    ].join(' ');
  }
}

String? extraOrderReason(List<ExtraIdea> choices, bool ml) {
  if (choices.length < 2 || choices[1].blocked) return null;
  final lead = choices[0], other = choices[1];
  if (lead.history.score == other.history.score) {
    if (lead.districtSignal == null ||
        other.districtSignal == null ||
        lead.districtSignal == other.districtSignal) {
      return null;
    }
    return ml
        ? 'ഈ സ്ഥലത്തെ കണക്കുകൾ തുല്യമാണ്. ജില്ലയിലെ കർഷകരുടെ ഫലങ്ങൾ അനുസരിച്ച് ആദ്യം ${lead.name} പരിശോധിക്കാം. വില ഉറപ്പാക്കൂ.'
        : 'Local records are tied. District learning suggests checking ${lead.name} first. Verify the buyer’s price.';
  }
  if (lead.history.days.isEmpty) {
    return ml
        ? '${other.name} വഴി നഷ്ടമോ വാങ്ങാൻ ആളില്ലാത്തതോ രേഖപ്പെടുത്തിയതിനാൽ ആദ്യം ${lead.name} നോക്കാം.'
        : 'You reported a loss or no buyer for ${other.name}. Check ${lead.name} first.';
  }
  return ml
      ? 'ഈ സ്ഥലത്തെ മിച്ചം, നഷ്ടം, വാങ്ങാൻ ആളില്ലാത്ത ദിവസങ്ങൾ നോക്കിയാണ് ${lead.name} ആദ്യം വെച്ചത്.'
      : 'I put ${lead.name} first using the days you recorded a gain, a loss or no buyer here.';
}

String extraHistoryKey(int plotId, ExtraKind kind) =>
    'extra_v1_${plotId}_${kind.name}';

// Buyer checks only. These are separate from gross crop output, which can
// already include by-products. Do not add a scenario to a crop projection.
// https://www.circot.icar.gov.in/icar-circot-mumbai-signed-mou-value-addition-banana-biomass
// https://revistas.unal.edu.co/index.php/refame/article/download/36444/46728?inline=1
// https://rarskum.kau.in/research-4
// https://www.fao.org/4/AC180E/AC180E07.htm
List<ExtraIdea> extraIdeas({
  required String crop,
  required bool ml,
  required bool? irrigation,
  required bool hasCattle,
  required DateTime now,
  SaleRound? round,
  Map? Function(ExtraKind kind)? records,
}) {
  String t(String en, String mal) => ml ? mal : en;
  ExtraHistory past(ExtraKind k) => ExtraHistory.read(records?.call(k), now);
  final result = <ExtraIdea>[];
  switch (canonicalCrop(crop)) {
    case 'banana':
      result.add(ExtraIdea(
          ExtraKind.leaves,
          t('Banana leaves', 'വാഴയില'),
          t('Ask a caterer how many leaves they will collect and the price per leaf. Protect the fruit crop. Check with the farm officer before cutting.',
              'സദ്യക്കാർ എത്ര ഇല എടുക്കും, ഒന്നിന് എത്ര തരും എന്ന് ചോദിക്കൂ. കുലയെ ബാധിക്കാതിരിക്കാൻ ഇല വെട്ടും മുമ്പ് കൃഷിഭവനിൽ ചോദിക്കൂ.'),
          t('A leaf order can bring a second sale. Cutting healthy leaves can cost you fruit. Confirm quality and safe use first.',
              'ഇലയ്ക്ക് വേറെ വില കിട്ടാം. നല്ല ഇല വെട്ടിയാൽ കുലയുടെ തൂക്കം കുറയാം. ഗുണവും സുരക്ഷയും ഉറപ്പാക്കൂ.'),
          t('labour, packing, delivery and any lost fruit income',
              'കൂലി, കെട്ടാനും എത്തിക്കാനുമുള്ള ചെലവ്, കുലയിൽ വരുന്ന നഷ്ടം'),
          'Banana leaf study • Universidad Nacional de Colombia',
          past(ExtraKind.leaves),
          districtSignal: round?.models['leaves']?.signal(saleDay(now))));
      result.add(ExtraIdea(
          ExtraKind.stems,
          t('Banana stems', 'വാഴപ്പിണ്ടി'),
          t('After bunch harvest, ask a banana fibre processor for a pickup price per kilo of fresh stem before moving it.',
              'കുല വെട്ടിയ ശേഷം വാഴനാര് എടുക്കുന്നവരോട് പച്ചത്തടിക്ക് പറമ്പിൽ വന്ന് കിലോയ്ക്ക് എത്ര തരുമെന്ന് ചോദിക്കൂ.'),
          t('The stem may have value for fibre. A price for finished fibre does not apply to fresh stems.',
              'വാഴത്തടിയിൽ നിന്ന് നാര് എടുക്കാം. നാരിന്റെ വില പച്ചത്തടിക്ക് കിട്ടില്ല.'),
          t('cutting, loading, transport and the value of mulch you give up',
              'വെട്ടുകൂലി, കയറ്റുകൂലി, യാത്ര, പകരം പുതയിടാനുള്ള ചെലവ്'),
          'ICAR–CIRCOT • Banana biomass',
          past(ExtraKind.stems),
          districtSignal: round?.models['stems']?.signal(saleDay(now))));
    case 'paddy':
      result.add(ExtraIdea(
          ExtraKind.straw,
          t('Paddy straw', 'വൈക്കോൽ'),
          t('Ask a local dairy farm for a pickup price per kilo of dry straw. Keep what you need at home.',
              'വീട്ടിലേക്ക് വേണ്ട വൈക്കോൽ മാറ്റിവയ്ക്കൂ. ബാക്കി ഉണങ്ങിയ വൈക്കോലിന് ക്ഷീരകർഷകർ കിലോയ്ക്ക് എത്ര തരുമെന്ന് ചോദിക്കൂ.'),
          hasCattle
              ? t('Your cattle may need bedding. Selling only helps if the price covers its replacement.',
                  'നിങ്ങളുടെ മാടുകൾക്ക് വിരിക്കാൻ വൈക്കോൽ വേണ്ടിവരാം. പകരം വാങ്ങുന്ന ചെലവും നോക്കൂ.')
              : t('A pickup can save delivery costs. Check whether straw is already included in the harvest sale.',
                  'പറമ്പിൽ വന്ന് എടുത്താൽ വണ്ടിക്കൂലി ലാഭിക്കാം. വൈക്കോൽ നേരത്തെ വിൽപ്പനയിൽ ഉൾപ്പെട്ടിട്ടുണ്ടോ എന്ന് നോക്കൂ.'),
          t('baling, labour, delivery and any replacement straw',
              'കെട്ടുകൂലി, പണിക്കൂലി, യാത്ര, പകരം വാങ്ങുന്ന വൈക്കോൽ'),
          'Kerala DES • Cost of cultivation, by-products',
          past(ExtraKind.straw),
          districtSignal: round?.models['straw']?.signal(saleDay(now))));
      result.add(ExtraIdea(
          ExtraKind.riceFish,
          t('Rice and fish', 'നെല്ലും മീനും'),
          irrigation == false
              ? t('You reported no irrigation. Do not stock fish. First check whether the field can reliably hold and control water.',
                  'നനയ്ക്കാൻ കഴിയില്ലെന്ന് പറഞ്ഞിട്ടുണ്ട്. മീൻ വിടരുത്. വെള്ളം നിലനിർത്താനും നിയന്ത്രിക്കാനും കഴിയുമോ എന്ന് ആദ്യം പരിശോധിക്കൂ.')
              : t('Before the next season ask a fisheries officer to check water control, bunds, a fish refuge, screens and pesticide exposure. Do not stock fish before clearance.',
                  'അടുത്ത സീസണിന് മുമ്പ് വെള്ളം, വരമ്പ്, മീനിന് ആഴമുള്ള ഇടം, വല, കീടനാശിനി സാധ്യത എന്നിവ ഫിഷറീസ് ഉദ്യോഗസ്ഥനെക്കൊണ്ട് പരിശോധിപ്പിക്കൂ. അതുവരെ മീൻ വിടരുത്.'),
          t('Rice and fish can share suitable wetlands. A pond or irrigation alone cannot establish suitability. Compare with growing rice alone.',
              'അനുയോജ്യമായ പാടത്ത് അധിക വരുമാനം കിട്ടാം. കുളമോ ജലസേചനമോ മാത്രം പോരാ. നെല്ല് മാത്രം കൃഷി ചെയ്യുന്നതുമായാണ് താരതമ്യം.'),
          t('field work, fish seed, feed, labour, harvest, transport and any lost rice income',
              'നിലമൊരുക്കൽ, മീൻകുഞ്ഞ്, തീറ്റ, കൂലി, വിളവെടുപ്പ്, യാത്ര, നെല്ലിൽ വരുന്ന നഷ്ടം'),
          'KAU Kumarakom • Oru Nellum Oru Meenum · FAO',
          past(ExtraKind.riceFish),
          districtSignal: round?.models['riceFish']?.signal(saleDay(now)),
          blocked: irrigation != true));
  }
  result.sort((a, b) {
    if (a.blocked != b.blocked) return a.blocked ? 1 : -1;
    final score = b.history.score.compareTo(a.history.score);
    if (score != 0) return score;
    if (a.districtSignal != null && b.districtSignal != null) {
      final signal = b.districtSignal!.compareTo(a.districtSignal!);
      if (signal != 0) return signal;
    }
    return a.kind.index.compareTo(b.kind.index);
  });
  return result;
}

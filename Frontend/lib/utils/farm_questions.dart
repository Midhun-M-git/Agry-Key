import 'crop_guide.dart';

/// Read-only intents only. Keep the recognizer's text for tools, consent,
/// buyer quotes and every other decision that changes data.
class FarmQuestions {
  static const _phrases = <String, List<String>>{
    'my farm': [
      'my farm',
      'my field',
      'how is my crop doing',
      'how can i earn more',
      'ente krishi',
      'ente krushi engane und',
      'കൃഷി എങ്ങനെയുണ്ട്',
      'എന്റെ കൃഷി എങ്ങനെയുണ്ട്',
      'എന്റെ കൃഷി എങ്ങനെ പോകുന്നു',
      'എന്റെ കൃഷി',
      'എന്ത് ചെയ്യണം',
      'मेरी फसल',
      'मेरा खेत',
      'என் நிலம்',
      'என் பயிர்',
      'నా పంట',
      'ನನ್ನ ಬೆಳೆ',
      'माझे शेत',
      'আমার ফসল',
      'મારો પાક',
      'ਮੇਰੀ ਫਸਲ',
      'ମୋ ଫସଲ',
      'میری فصل'
    ],
    'profit': [
      'profit',
      'how much profit',
      'how much will i get',
      'what will i earn',
      'what will be left',
      'what about my profit',
      'will i make money',
      'ente labham',
      'labham ethra',
      'labham ethra kittum',
      'laabham ethra',
      'ethra labham',
      'ലാഭം',
      'എത്ര ലാഭം',
      'ലാഭം എത്ര കിട്ടും',
      'എത്ര രൂപ മിച്ചം വരും',
      'कितना फायदा होगा',
      'कितना मुनाफा होगा',
      'मुनाफा',
      'எவ்வளவு லாபம்',
      'ఎంత లాభం',
      'ಎಷ್ಟು ಲಾಭ',
      'किती नफा',
      'কত লাভ',
      'કેટલો નફો',
      'ਕਿੰਨਾ ਮੁਨਾਫਾ',
      'କେତେ ଲାଭ',
      'کتنا منافع'
    ],
    'will it rain': [
      'will it rain',
      'any rain',
      'is it going to rain',
      'rain forecast',
      'mazha peyyumo',
      'mazha undo',
      'mazha varumo',
      'mazha indavo',
      'മഴ പെയ്യുമോ',
      'മഴ വരുമോ',
      'മഴയുണ്ടാവുമോ',
      'മഴ ഉണ്ടാവുമോ',
      'बारिश होगी',
      'क्या बारिश होगी',
      'बारिश होगी क्या',
      'barish hogi',
      'மழை வருமா',
      'மழை பெய்யுமா',
      'వర్షం వస్తుందా',
      'ಮಳೆ ಬರುತ್ತಾ',
      'पाऊस पडेल का',
      'বৃষ্টি হবে',
      'વરસાદ આવશે',
      'ਮੀਂਹ ਪਵੇਗਾ',
      'ବର୍ଷା ହେବ',
      'بارش ہوگی',
      'বৰষুণ হ’বনে'
    ],
    'price today': [
      'price today',
      'what is the rate today',
      'today rate',
      'market rate today',
      'innathe vila',
      'innu entha vila',
      'innathe vila ethra',
      'innathe rate',
      'ഇന്ന് എന്താ വില',
      'ഇന്നത്തെ വില എത്ര',
      'ഇന്നത്തെ വില',
      'ഇന്ന് കിലോയ്ക്ക് എത്ര',
      'आज का भाव',
      'आज क्या भाव है',
      'आज का दाम',
      'aaj ka bhav',
      'இன்றைய விலை',
      'ఈ రోజు ధర',
      'ಇಂದಿನ ಬೆಲೆ',
      'आजचा भाव',
      'আজকের দাম',
      'આજનો ભાવ',
      'ਅੱਜ ਦਾ ਭਾਅ',
      'ଆଜିର ଦାମ',
      'آج کا بھاؤ',
      'আজিৰ দাম'
    ],
    'other crops': [
      'another option',
      'what else could i plant',
      'what are my alternatives',
      'vere enthu krishi cheyyam',
      'vere entha krishi cheyyan pattuka',
      'മറ്റെന്ത് നടാം',
      'വേറെ എന്തൊക്കെ നടാം',
      'और कौन सी फसल',
      'வேறு பயிர்'
    ],
    'other income': [
      'how else can i earn',
      'any extra income',
      'any side income',
      'vere varumanam',
      'വേറെ വരുമാനം ഉണ്ടോ',
      'അധിക വരുമാനം',
      'अतिरिक्त आय'
    ],
  };

  static final _index = {
    for (final group in _phrases.entries)
      for (final phrase in group.value) phrase: group.key,
  };

  static String _clean(String words) => CropGuide.clean(words)
      .replaceAll(RegExp(r'[\s,，]+'), ' ')
      .replaceFirst(RegExp(r'[।؟]+$'), '')
      .trim();

  static String? intent(String words) => _index[_clean(words)];

  /// A close alternative must be corroborated by the best transcript.
  /// Allow at most one inserted, deleted or substituted letter, preserving
  /// word count. Never infer a topic if alternatives disagree.
  static String recover(String best, Iterable<String> alternatives) {
    final top = _clean(best);
    if (_index.containsKey(top) ||
        top.length < 7 ||
        RegExp(r'[^\p{L}\p{M} ]', unicode: true).hasMatch(top)) {
      return best;
    }
    final matches = <String, String>{};
    for (final raw in alternatives.take(3)) {
      final candidate = _clean(raw);
      final topic = _index[candidate];
      if (topic != null) matches[topic] = candidate;
    }
    if (matches.length != 1) return best;
    final next = matches.values.single;
    if (top.split(' ').length != next.split(' ').length ||
        (top.length - next.length).abs() > 1) {
      return best;
    }
    var i = 0;
    while (i < top.length && i < next.length && top[i] == next[i]) {
      i++;
    }
    final a = top.substring(i + (top.length >= next.length ? 1 : 0));
    final b = next.substring(i + (next.length >= top.length ? 1 : 0));
    return a == b ? next : best;
  }
}

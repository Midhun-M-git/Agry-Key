enum ReplyStyle {
  auto,
  brief,
  detail;

  static ReplyStyle? requested(String text) {
    final q = text.toLowerCase().trim();
    if ([
          'keep it short',
          'short answer',
          'short version',
          'make it shorter',
          'in short',
          'just the number',
          'just tell me the answer',
          'in a hurry',
          'ചുരുക്കി',
          'ചുരുക്കത്തിൽ',
          'വേഗം പറയൂ',
          'ചുരുക്കിപ്പറയൂ',
          'churukki',
          'short aayi'
        ].any(q.contains) ||
        q == 'shorter') {
      return brief;
    }
    if ([
      'explain more',
      'explain that',
      'in detail',
      'more detail',
      'tell me more',
      'step by step',
      'how did you calculate',
      'break it down',
      'വിശദമായി',
      'വിശദീകരി',
      'കൂടുതൽ പറയൂ',
      'എങ്ങനെ കണക്കാക്കി',
      'വിശദമാക്കി',
      'വിശദമായിട്ട്',
      'vishadamayi'
    ].any(q.contains)) {
      return detail;
    }
    if (['normal answers', 'talk normally', 'സാധാരണ പോലെ'].contains(q)) {
      return auto;
    }
    return null;
  }

  static bool restatesLast(String text) {
    final remaining = text.toLowerCase().replaceAll(
        RegExp(
            r'please|can you|could you|would you|explain that|explain more|in detail|more details?|tell me more|how did you calculate|step by step|break it down|just the number|shorter|make it|keep it short|short answer|short version|in short|just tell me the answer|വിശദമായി|വിശദീകരിക്കൂ|ചുരുക്കി|ചുരുക്കത്തിൽ|പറയൂ|കൂടുതൽ|എങ്ങനെ കണക്കാക്കി|vishadamayi|churukki|short aayi|[.!?, ]'),
        '');
    return remaining.isEmpty && requested(text) != null;
  }

  static bool estimateQuestion(String text) =>
      RegExp(r'\b(profit|take home|how much will i earn|how much can i earn|what will i make|what will i get)\b|ലാഭം|എത്ര കിട്ടും|എത്ര മിച്ചം',
              caseSensitive: false)
          .hasMatch(text) &&
      !RegExp(r'[0-9]|\b(if|fall|drop|less|more|instead|compare|loss|price|extra|worried|scared|afraid|risk|weather|fertilizer|loan)\b|കുറഞ്ഞാൽ|കൂടിയാൽ|വില|നഷ്ടം|വേറെ',
              caseSensitive: false)
          .hasMatch(text);
}

// Accept and retain the complaint before attempting optional map lookup.
// The intake service requires a confirmed pin, map result or written address.
export async function submitIntake({ submit, resolveLocation, context, district }) {
  let response = await submit();
  let locationResult = null;
  if (!response.done && response.location_required) {
    try {
      locationResult = await resolveLocation(context, district);
    } catch {
      locationResult = {
        status: "unavailable",
        candidates: [],
        message:
          "Your complaint draft is saved. Map lookup is temporarily unavailable. Retry by continuing with a place name, or select an issue-location pin before creating the ticket.",
      };
    }
  }
  if (locationResult && response.location_required) {
    const hindi = ["hi", "hinglish", "awadhi", "bhojpuri"].includes(response.language);
    let question;
    if (locationResult.written_location && !locationResult.candidates?.length) {
      const label = locationResult.written_location.label;
      question = hindi
        ? `आपका दिया पता मिला: ${label}। नीचे “इस लिखित पते का उपयोग करें” चुनें, फिर आगे बढ़ें। पता दोबारा लिखने की जरूरत नहीं है।`
        : `We found the address you provided: ${label}. Choose “Use this written address” below, then continue. You do not need to type it again.`;
    } else if (locationResult.candidates?.length) {
      question = hindi
        ? "आपके संदेश से स्थान मिला है। नीचे मिले स्थान की पुष्टि करें, फिर आगे बढ़ें।"
        : "We found a possible location from your message. Confirm the suggested location below, then continue.";
    } else {
      question = locationResult.message;
    }
    response = { ...response, question: question || response.question };
  }
  return { response, locationResult };
}

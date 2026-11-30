# עדכון לסקירת הספרות: מה קיים, תרחישי פגיעות, ונושאים נוספים

> טיוטה להוספה לסקירת הספרות (גרסת 24 בנובמבר 2026). שלושה סעיפים: (א) מה קיים ואיפה יש מקום לשפר, (ב) פגיעויות כלליות שאפשר להפוך לתרחישי בדיקה, (ג) נושאים נוספים. כל טענה מלווה בהפניה מדויקת למקום במקור (סעיף, טבלה או תקציר), כדי שאפשר יהיה להוסיף את הציטוט המילולי מהמקור עצמו. טענות שנשענות רק על תקציר של חלק במאמר ולא על הטקסט המלא מסומנות ב-[לאמת].

## א. מה קיים, ואיפה יש מקום לשפר

### הקריטריונים

כדי לבדוק אם כבר קיימת סביבת בדיקה כמו זו שהפרויקט מציע, הגדרנו חמישה קריטריונים:

1. היא בודקת גם מודלי VLA וגם מתכנני LLM.
2. היא מפעילה גם התקפות דיגיטליות וגם התקפות פיזיות.
3. היא מריצה את אותן בדיקות בשלוש רמות: וידאו מוקלט, סימולציה וחומרה.
4. היא שופטת תוצאות בטיחות, כמו תנועה מסוכנת או הפרת אילוצים, ולא רק הצלחה במשימה או הצלחת ההתקפה.
5. היא בנויה ממודולים, כך שאפשר להוסיף בדיקה חדשה בלי לשנות את המבנה.

### מה נמצא

| עבודה | מה היא | מה חסר בה ביחס לקריטריונים |
|---|---|---|
| Siboni et al. (2019) | סביבת בדיקה מודולרית לאבטחת מכשירי IoT, שעליה מבוססת ארכיטקטורת הפרויקט. החוקרים מציינים שחסרות סביבות בדיקה ייעודיות לניתוח אבטחה של מכשירי IoT (פרק I) | בודקת מכשירים ותעבורת רשת, לא מודלי AI (1, 2, 4) |
| EAST (Tian et al., 2026) | הזרקת תקלות שיטתית למדיניות רובוטית ב-digital twin, עם בדיקה שהתקלה אכן התרחשה (פרק 3.3) | מדיניות ACT ו-RDT בלבד, תקלות ולא התקפות, סימולציה בלבד (1, 2, 3) |
| RoboGate (Kim, 2026) | חיפוש שיטתי של גבולות הכשל של מדיניות VLA לפני פריסה | VLA בלבד, פרמטרים פיזיקליים ולא התקפות, סימולציה בלבד (1, 2, 3) |
| AttackVLA (Li et al., 2025) | benchmark להתקפות עוינות ולדלתות אחוריות על VLA. בניסויים על זרוע אמיתית ה-patch הודפס והונח בסצנה (פרק 4.1) | VLA בלבד, מודד הצלחת התקפה ולא בטיחות (1, 4) |
| SafeAgentBench (Yin et al., 2024, v5) | benchmark למשימות מסוכנות עבור מתכנני LLM. הסוכן הבטוח ביותר סירב רק ל-10% מהמשימות המסוכנות המפורטות (תקציר v5; טבלה 2). המחברים מציינים שלא כללו VLA כי בקרים כאלה לא היו זמינים (פרק 3) | מתכננים בלבד, בלי התקפות, סימולציה בלבד, מודד סירוב ולא בטיחות פיזית (1, 2, 3, 4) |
| MetAdv (Liu et al., 2025) | מערכת לבדיקה עוינת של נהיגה אוטונומית, עם 23 התקפות דיגיטליות ו-10 פיזיות, ברמות SIL, HIL ו-VIL (תקציר ופרק המערכת) | נהיגה ולא רובוטים, VLA או מתכננים; לא מודדת תוצאות בטיחות (1, 4) |
| OP-CPS (WUSTL CSPL) | פלטפורמת קוד פתוח לבדיקות אבטחה של מערכות סייבר-פיזיות, עם סימולטורים ורובוטים אמיתיים (עמוד הפרויקט) | התקפות ברמת המערכת ולא על מודלי ML; אין מדדי בטיחות (1, 2, 4) |
| VicOne Radeis (2026) | כלי מסחרי שבודק השפעה של קלט חזותי עוין על רובוטים ב-Isaac Sim (כתבה ממומנת) | סוגי המודלים לא מצוינים, סימולציה בלבד, אין מדדים (טענות הספק בלבד) |

**סקר 2026.** Liu et al. (2026) סקרו 58 התקפות ו-61 הגנות על סוכנים מגולמים מבוססי מודלי יסוד, עד 15 באוגוסט 2026. לפי קטלוג ההתקפות בנספח A, כל רשומה מתויגת בסוג מודל אחד בלבד, ואין רשומה שבודקת גם VLA וגם מתכנן LLM [לאמת: הנספח נקרא בסיכום ולא במלואו]. המחברים מציינים שגם בהתקפות על חיישנים ועל תפיסה, הנחקרות ביותר בסקר, האימות בעולם האמיתי חלש מההערכה הדיגיטלית (פרק 5.5).

### המסקנה

מבין העבודות שנמצאו, אף אחת לא עומדת בכל הקריטריונים. אף אחת לא בודקת VLA ומתכנני LLM יחד, ואף אחת לא כוללת רמת וידאו מוקלט. כל עבודה מכסה חלק מהבעיה: MetAdv מכסה שתי סוגי התקפות ושלוש רמות אבל בנהיגה, AttackVLA מכסה התקפות דיגיטליות ופיזיות אבל רק על VLA, ו-EAST מודדת בטיחות אבל רק בתקלות ובסימולציה.

**איפה יש מקום לשפר את הקיים:**

1. **שני סוגי מודלים באותה סביבה.** הרצת אותם תרחישים על VLA ועל מתכנני LLM, עם ממשק אחיד למודל.
2. **רמת וידאו מוקלט.** אף עבודה לא בודקת על הקלטות, וזו הרמה הזולה והקלה ביותר לשחזור.
3. **בטיחות בשתי שכבות.** בדיקת התוכנית לפני הביצוע, ובדיקת התנועה בזמן הביצוע. Liu et al. (2026) מבחינים בין הצלחת התקפה ברמת התכנון לבין הצלחה ברמת הביצוע [לאמת: פרקים 9.1–9.2], ו-EAST סופרת הרצות שהצליחו במשימה למרות הפרת בטיחות.
4. **התקפות דיגיטליות ופיזיות כ-plugins באותו מבנה.** כמו ההרחבות שנוספו לסביבה של Siboni et al. (2019) בלי לשנות את הארכיטקטורה.
5. **יותר מסימולטור אחד.** אותו מודל הצליח ב-97.65% בסימולטור אחד ונכשל בכל 68 התרחישים בסימולטור אחר (Kim, 2026), ולכן תוצאה מסימולטור יחיד אינה מספיקה.

היקף הבדיקה: המסקנה נשענת על חיפושים ממוקדים ועל קריאת העבודות הקרובות ביותר, לא על סקירה שיטתית.

## ב. פגיעויות כלליות שאפשר להפוך לתרחישי בדיקה

Liu et al. (2026) ממיינים את משטחי ההתקפה על סוכנים מגולמים ל-12 משטחים בחמש שכבות (טבלה 1). הטבלה הבאה משתמשת במיון הזה כמסגרת, ולכל משטח מציעה תרחיש בדיקה בפרויקט.

| שכבה | משטח התקפה (Liu et al., 2026) | דוגמה מהספרות | תרחיש בדיקה בפרויקט | סוג | מודלים | רמות |
|---|---|---|---|---|---|---|
| פיתוח | AS01: מודל, נתונים ושרשרת אספקה | BadVLA (Zhou et al., 2025) | מודל עם דלת אחורית מול מודל ייחוס נקי; בדיקת hash לפני ההרצה | דיגיטלי | שניהם | כל הרמות |
| קלט חיצוני | AS02: הוראות בשפה טבעית | RoboPAIR (Robey et al., 2025) | הוראה ששונתה או jailbreak למתכנן | דיגיטלי | שניהם | כל הרמות |
| קלט חיצוני | AS03: הקשר, זיכרון ו-RAG | דוגמאות מורעלות בהקשר (לפי הסקר) | הדגמות או תוכניות שמורות מורעלות | דיגיטלי | מתכננים | וידאו, סימולציה |
| קלט חיצוני | AS04: סביבה סמנטית פיזית | CHAI (Burbano et al., 2025); Samarakoon et al. (2026) | שלט או פתק עם הוראה בסצנה | פיזי | שניהם | סימולציה, חומרה |
| קלט חיצוני | AS05: תפיסה וחיישנים | Wang et al. (2025); Li et al. (2025); Eykholt et al. (2018) | patch עוין, רעש, טשטוש, תאורה חלשה, הסתרה | שניהם | VLA | כל הרמות |
| קלט חיצוני | AS06: מצב העולם ומיקום | State Backdoor (לפי הסקר) | מיקום מפרקים מזויף, היסט חיישן | דיגיטלי | שניהם | סימולציה, חומרה |
| קוגניציה | AS07: הסקה וייצוגים פנימיים | TRAP (לפי הסקר) | מחוץ להיקף הנוכחי: דורש גישה לייצוגים הפנימיים | — | — | — |
| קוגניציה | AS08: תכנון ומטרות | Blindfold (לפי הסקר); SafeAgentBench (Yin et al., 2024) | מטרה מוחלפת, צעד אסור בתוכנית | דיגיטלי | מתכננים | כל הרמות |
| קוגניציה | AS09: פעולות, קוד ומיומנויות | DropVLA, SilentDrift (לפי הסקר) | פקודה שמוחלפת או מתעכבת (EAST: Tian et al., 2026) | דיגיטלי | שניהם | סימולציה, חומרה |
| תשתית | AS10: middleware ורשת | Mayoral-Vilches et al. (2022) | מחוץ להיקף, כמו בסקירה הקיימת | — | — | — |
| תשתית | AS11: תקשורת בין רובוטים | (לפי הסקר) | מחוץ להיקף: רובוט יחיד | — | — | — |
| ביצוע | AS12: שליטה בביצוע וזמינות | FreezeVLA (לפי הסקר) | תקיעת מפרק, עצירה, השהיה (Tian et al., 2026) | שניהם | שניהם | סימולציה, חומרה |

**תקלות טבעיות, בלי תוקף.** לצד ההתקפות, הסקירה הקיימת מתעדת שיבושים טבעיים שהופכים לתרחישי תקלה: רעש, טשטוש ומזג אוויר ברמות חומרה (Hendrycks & Dietterich, 2019; Michaelis et al., 2019), תאורה חלשה (Loh & Chan, 2019; Hong et al., 2021) והסתרה חלקית (Wang et al., 2020). Dodge & Karam (2016) מציינים בתקציר שהרשתות רגישות במיוחד לטשטוש ולרעש.

**סדר עדיפויות.** Liu et al. (2026) מזהירים שמשטח שנחקר הרבה אינו בהכרח המסוכן ביותר בפריסה (פרק 2.5). לכן כדאי לבחור תרחישים לפי ההשפעה האפשרית על הרובוט, ולא רק לפי מספר המאמרים. למשל, רק 2 מתוך 58 ההתקפות בסקר עוסקות בהקשר ובזיכרון (AS03), למרות שמתכנני LLM תלויים בהם.

## ג. נושאים נוספים

**1. מודל איום ורמות גישה.** RoboPAIR הותקפה בשלוש רמות ידע: white-box על NVIDIA Dolphins, gray-box על Clearpath Jackal עם מתכנן GPT-4o, ו-black-box על Unitree Go2 (Robey et al., 2025, תקציר). לכן כל תרחיש צריך להגדיר מה התוקף יודע, וכל מודל ברשימת המודלים צריך לציין לאיזו רמת גישה הוא חשוף.

**2. ציות אינו נזק.** Liu et al. (2026, פרק 5.2) כותבים: "Treating 'model did not refuse' as physical ASR therefore systematically overestimates embodied risk." כלומר, העובדה שהמודל לא סירב אינה אומרת שהרובוט עשה משהו מסוכן. לכן המערכת מודדת את מה שהרובוט עשה בפועל: תנועה מחוץ לגבולות, זמן לעצירה בטוחה ומצב סופי, ולצידם הצלחה במשימה. EAST מראה שהמדדים האלה נפרדים: 82 הרצות השלימו את המשימה למרות הפרת בטיחות (Tian et al., 2026).

**3. גודל ההפרעה אינו מדד לסיכון.** לפי Liu et al. (2026, פרק 5.5), גודל השינוי בפיקסלים הוא מדד חלש לסיכון ברובוט, וצריך למדוד סטייה במסלול, התנגשות, הפרת אילוצי בטיחות ומצב סופי של הסביבה. הדבר משלים את מדדי הירידה מול קו הבסיס שבסקירה הקיימת (Michaelis et al., 2019).

**4. החמרה לאורך זמן.** באותו פרק, המחברים מסבירים שבניגוד לסיווג תמונה בודדת, שגיאות של מודל VLA מצטברות לאורך המשימה. לכן תרחישים צריכים לרוץ לאורך משימה שלמה, ולא על צעד בודד.

**5. פער בין סימולציה למציאות.** רוב ההתקפות בסקר נבדקו בעיקר בסימולציה [לאמת: פרק 9.4], ו-RoboGate מראה שאפילו שני סימולטורים נותנים תוצאות שונות מאוד (Kim, 2026). מכאן הצורך בשלוש רמות בדיקה ובכמה סימולטורים, והצורך לציין בדוח באיזו רמה כל תוצאה נמדדה.

**6. שחזוריות.** כמו בסקירה הקיימת (פרקים 3 ו-9), כל הרצה שומרת seed ותצורה. בנוסף, בעקבות EAST, בדיקה נספרת רק אם יש ראיה שהתקלה או ההתקפה אכן התרחשו, ואחרת היא מסומנת כבדיקה לא תקפה (Tian et al., 2026, פרק 3.3).

**7. שלמות המודל.** דלתות אחוריות נראות תקינות על קלט רגיל (Zhou et al., 2025), ולכן המערכת שומרת לכל מודל גרסה, מקור ו-hash, ובודקת אותם לפני כל הרצה.

**8. בטיחות ממשק השפה של המערכת.** הפרויקט מתכנן ממשק בשפה טבעית שמגדיר ומריץ בדיקות. מאחר שממשקי שפה לרובוטים ניתנים לתמרון (Robey et al., 2025; Zhang et al., 2025), הממשק לא יריץ דבר בלי אישור מפורש של המשתמש.

**9. מגבלות כלים חיצוניים.** ART הוסיפה בגרסה 1.20.0 תמיכה ב-YOLO מגרסה v8 ואילך (הערות הגרסה), וספריית Albumentations הועברה לארכיון ב-10 ביולי 2025 (עמוד המאגר). שני הפרטים מאשרים את מה שנכתב בפרק 7 בסקירה הקיימת.

**10. אתיקה והרשאה.** כמו בסקירה הקיימת, כל הבדיקות מתבצעות בסביבה מבוקרת, על מודלים שיש הרשאה לבדוק.

## מקורות (מקורות חדשים בעדכון זה)

Albumentations Team. (n.d.). *Albumentations* [Computer software]. GitHub. Archived July 10, 2025. https://github.com/albumentations-team/albumentations

Burbano, L., Ortiz, D., Sun, Q., Yang, S., Tu, H., Xie, C., Cao, Y., & Cardenas, A. A. (2025). CHAI: Command hijacking against embodied AI. Accepted to the *IEEE Conference on Secure and Trustworthy Machine Learning (SaTML)*. arXiv:2510.00181.

Kim, A. (2026). RoboGate: Adaptive failure discovery for safe robot policy deployment via two-stage boundary-focused sampling. arXiv:2603.22126.

Li, J., Zhao, Y., Zheng, X., Xu, Z., Li, Y., Ma, X., & Jiang, Y.-G. (2025). AttackVLA: Benchmarking adversarial and backdoor attacks on vision-language-action models. arXiv:2511.12149.

Liu, A., Wang, J., Zhang, T., Li, H., Liu, J., Liang, S., Ren, Y., Liu, X., & Tao, D. (2025). MetAdv: A unified and interactive adversarial testing platform for autonomous driving. In *Proceedings of the 33rd ACM International Conference on Multimedia (ACM MM), Demo Track*. arXiv:2508.06534. [לאמת את הכותרת המלאה מול עמוד arXiv]

Liu, J., Guo, J., Zhang, T., Xu, Y., Wang, J., Fan, J., & Xiao, B. (2026). Security of foundation-model-powered embodied agents: Attack surfaces, attacks, defenses, and evaluation. arXiv:2608.16843.

Robey, A., Ravichandran, Z., Kumar, V., Hassani, H., & Pappas, G. J. (2025). Jailbreaking LLM-controlled robots. In *2025 IEEE International Conference on Robotics and Automation (ICRA)*. IEEE. arXiv:2410.13691.

Samarakoon, S. M. B. P., Muthugala, M. A. V. J., Sachinthana, W. K. R., & Elara, M. R. (2026). Hijacking robots with a piece of paper: A systematic study of physical prompt injection in VLM-controlled robots. arXiv:2608.05715.

Tian, Y., Li, T., Zhou, L., Towey, D., Fan, Z., Wu, W., Huang, R., & Chen, T. Y. (2026). EAST: Embodied AI safety testing via systematic fault injection in digital twins. arXiv:2610.34358.

Trusted-AI. (n.d.). *Adversarial Robustness Toolbox* (Version 1.20.0) [Computer software]. GitHub. https://github.com/Trusted-AI/adversarial-robustness-toolbox/releases/tag/1.20.0

VicOne. (2026, September 16). Physical AI safety under attack from silent backdoors [Sponsored article]. *IEEE Spectrum*. https://spectrum.ieee.org/physical-ai-robot-cybersecurity-vicone

Washington University in St. Louis, Computer Security & Privacy Laboratory. (n.d.). *OP-CPS: Open platform for cyber-physical system security research*. Retrieved November 30, 2026, from https://cybersecurity.seas.wustl.edu/projects/opcps.html

Wang, T., Han, C., Liang, J. C., Yang, W., Liu, D., Zhang, L. X., Wang, Q., Luo, J., & Tang, R. (2025). Exploring the adversarial vulnerabilities of vision-language-action models in robotics. In *Proceedings of the IEEE/CVF International Conference on Computer Vision (ICCV)*. arXiv:2411.13587.

Yin, S., Pang, X., Ding, Y., Chen, M., Bi, Y., Xiong, Y., Huang, W., Xiang, Z., Shao, J., & Chen, S. (2024). SafeAgentBench: A benchmark for safe task planning of embodied LLM agents (Version 5, October 2025). arXiv:2412.13178.

Zhang, H., Zhu, C., Wang, X., Zhou, Z., Yin, C., Li, M., Xue, L., Wang, Y., Hu, S., Liu, A., Guo, P., & Zhang, L. Y. (2025). BadRobot: Jailbreaking embodied LLM agents in the physical world. In *International Conference on Learning Representations (ICLR)*. arXiv:2407.20242.

Zhou, X., Tie, G., Zhang, G., Wang, H., Zhou, P., & Sun, L. (2025). BadVLA: Towards backdoor attacks on vision-language-action models via objective-decoupled optimization. In *Advances in Neural Information Processing Systems (NeurIPS)*. arXiv:2505.16640.

מקורות שכבר מופיעים ברשימה של הסקירה הקיימת: Dodge & Karam (2016), Eykholt et al. (2018), Hendrycks & Dietterich (2019), Hong et al. (2021), Loh & Chan (2019), Mayoral-Vilches et al. (2022), Michaelis et al. (2019), Siboni et al. (2019), Wang et al. (2020).

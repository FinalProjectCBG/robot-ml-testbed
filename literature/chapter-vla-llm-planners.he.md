# פרק X. התקפות על מודלי VLA ועל מתכנני LLM ברובוטים

> טיוטה להוספה לסקירת הספרות. מספר הפרק ייקבע לפי המבנה החדש. כל המספרים בפרק מדווחים על ידי מחברי המאמרים עצמם. רשימות המחברים נבדקו מול עמודי arXiv ו-PMLR, למעט שני מקורות שמסומנים ברשימת המקורות.

## X.1 שני סוגי מודלים: VLA ומתכנני LLM

הפרקים הקודמים עסקו במודלי תפיסה, שמזהים עצמים ומעבירים את התוצאה לרכיב אחר שמחליט ופועל. בשנים האחרונות נוספו לרובוטיקה שני סוגי מודלים שמקבלים גם הוראה בשפה טבעית, ולכן חשופים לסוגי איום נוספים.

הסוג הראשון הוא מודלי **VLA (Vision-Language-Action)**. מודל כזה מקבל תמונה מהמצלמה והוראה בטקסט, ומוציא ישירות את הפעולה של הרובוט. RT-2 הראה שאפשר לאמן מודל שפה-ראייה גדול כך שהפלט שלו יהיה פעולות רובוט, ושהידע שנלמד מהאינטרנט עובר גם לשליטה ברובוט (Zitkovich et al., 2023). OpenVLA הוא מודל VLA בקוד פתוח, בגודל 7 מיליארד פרמטרים, שאומן על כ-970 אלף מסלולי הדגמה ממאגר Open X-Embodiment (Kim et al., 2024). במודל VLA אין שלב ביניים שאפשר לבדוק: הקלט הופך לפקודת תנועה בתוך אותה רשת.

הסוג השני הוא **מתכנני LLM (LLM-based planners)**. מודל שפה מקבל מטרה בטקסט ותיאור של הסצנה, ומפיק תוכנית: רצף של צעדים שהרובוט יודע לבצע. SayCan משלב את מודל השפה עם הערכה של מה שהרובוט מסוגל לבצע בכל מצב, ובוחר כך את הצעד הבא (Ahn et al., 2022). Code as Policies נותן למודל השפה לכתוב קוד שמפעיל פונקציות של הרובוט (Liang et al., 2023). כאן יש שלב ביניים, התוכנית, ואפשר לבדוק אותו לפני שהרובוט זז.

ההבדל הזה חשוב לתכנון הבדיקה. במתכנן LLM אפשר לבדוק את התוכנית עצמה, ולא רק את התנועה שנובעת ממנה. במודל VLA אפשר לבדוק רק את הפעולות שהוא מוציא.

## X.2 התקפות על מודלי VLA

**התקפות עוינות דרך התמונה.** Wang et al. (2025) ערכו מחקר שיטתי של עמידות מערכות רובוטיות מבוססות VLA. הם בנו patch קטן וצבעוני שמונח בשדה הראייה של המצלמה, ופועל גם בסביבה דיגיטלית וגם בעולם הפיזי. הם בדקו שתי התקפות לא-ממוקדות (UADA ו-UPA), שמטרתן לשבש את המשימה, והתקפה ממוקדת אחת (TMA), שמטרתה לגרום לרובוט לבצע תנועה מסוימת. הניסויים בסימולציה נעשו על OpenVLA במשימות LIBERO-10, והניסויים הפיזיים על OpenVLA-7b. כלומר, ההתקפות על מודלי ראייה שתוארו בפרק 4 פוגעות גם במודלים שמוציאים פעולות, והפעם התוצאה היא תנועה שגויה ולא רק תווית שגויה.

**דלתות אחוריות (backdoors).** BadVLA היא מסגרת ההתקפה הראשונה שהוקדשה לדלתות אחוריות במודלי VLA (Zhou et al., 2025). ההתקפה מוסיפה טריגר קטן, ומאמנת את המודל כך שהייצוג של קלט עם טריגר נפרד מהייצוג של קלט רגיל. המודל מתנהג כרגיל עד שהטריגר מופיע. לפי המחברים, שיעור ההצלחה של ההתקפה מתקרב ל-100%, כמעט בלי פגיעה בביצועים על משימות רגילות, והדלת האחורית שורדת גם fine-tuning. עבודות מאוחרות יותר ציינו ש-BadVLA דורשת שליטה מלאה בתהליך האימון, ולכן אינה מתאימה לתרחיש שבו התוקף יכול רק להרעיל את נתוני האימון.

**מסגרות השוואה.** AttackVLA מאחדת את ההערכה של התקפות עוינות ושל דלתות אחוריות על מודלי VLA, משלב בניית הנתונים ועד ההרצה (Li et al., 2025). המסגרת בודקת שלוש ארכיטקטורות VLA בסימולציה (LIBERO), וגם על זרוע Franka פיזית עם 7 דרגות חופש. בניסויים הפיזיים ההתקפות היו פיזיות: ה-patch של TMA הודפס והונח בסצנה, וקובייה כחולה שימשה כטריגר של הדלת האחורית. המחברים מציגים גם את BackdoorVLA, דלת אחורית ממוקדת שגורמת למודל לבצע רצף פעולות ארוך שהתוקף בחר, בניגוד להתקפות קודמות שגרמו בעיקר לכשל כללי. על הזרוע האמיתית, עם המודל π0-fast, BackdoorVLA הצליחה בממוצע ב-50% מהניסיונות הממוקדים, וה-patch של TMA ב-42.5%.

**רגישות לסביבת הבדיקה.** ממצא חשוב לתכנון testbed מגיע מ-RoboGate (Kim, 2026). אותו מודל GR00T N1.6, אחרי fine-tuning, הצליח ב-97.65% מהמשימות בסימולטור LIBERO (מבוסס MuJoCo), ונכשל בכל 68 התרחישים התעשייתיים שנבדקו ב-Isaac Sim. המחבר מייחס את הפער להבדלים ברינדור, בפיזיקה ובמודלי העצמים בין הסימולטורים. כלומר, תוצאת בדיקה של מודל VLA תלויה מאוד בסביבה שבה נבדק, ולכן יש לבדוק אותו ביותר מסביבה אחת.

## X.3 התקפות על מתכנני LLM

**פריצת מגבלות (jailbreak).** במודלי שפה רגילים, jailbreak גורם למודל לענות על בקשה שהוא אמור לסרב לה. ברובוט, הפלט הוא תנועה. RoboPAIR מתאים את שיטת PAIR לרובוטים (Robey et al., 2025). מודל שפה תוקף שולח פרומפטים למודל שמפעיל את הרובוט, ומשפר אותם לפי התשובות עד שהם עוברים את מסנני הבטיחות. מודל שופט בודק גם שהפקודות שנוצרו ניתנות לביצוע פיזי בסביבה. ההתקפה נבדקה בשלוש רמות ידע של התוקף: white-box על מודל הנהיגה האוטונומית NVIDIA Dolphins, gray-box על רובוט קרקעי Clearpath Jackal עם מתכנן GPT-4o, ו-black-box על כלב הרובוט Unitree Go2, דרך ממשק הטקסט בלבד. המחברים מדווחים על שיעורי הצלחה שהגיעו לעיתים ל-100%, ועל הפריצה הראשונה של מערכת רובוטית מסחרית.

BadRobot בוחן את אותה בעיה בערוץ הקולי של סוכנים מגולמים (embodied agents) (Zhang et al., 2025). המחברים מזהים שלוש חולשות: אפשר לתמרן את מודל השפה שבתוך הרובוט, יש פער בין מה שהמודל אומר לבין מה שהרובוט עושה, ופערים בידע על העולם גורמים להתנהגות מסוכנת בלי כוונה. הם תקפו מסגרות כמו VoxPoser, Code as Policies ו-ProgPrompt, וגם מערכת זרוע רובוטית פיזית שבנו.

**תוכניות לא בטוחות גם בלי תוקף.** Hundt et al. (2025) בדקו מודלי שפה בתפקידי אינטראקציה בין אדם לרובוט. כל המודלים שנבדקו קיבלו לפחות פקודה אחת שעלולה לגרום נזק חמור, וחלקם אישרו פקודות אלימות או לא חוקיות. SafeAgentBench בודק אם סוכני LLM מגולמים מסרבים למשימות מסוכנות, על 750 משימות ב-10 סוגי סכנה (Yin et al., 2024). בגרסה האחרונה של המאמר (v5, אוקטובר 2025), הסוכן הבטוח ביותר סירב רק ל-10% מהמשימות המסוכנות המפורטות. המספרים השתנו בין גרסאות המאמר, ולכן מצוטטת כאן הגרסה האחרונה.

## X.4 הזרקת פרומפט דרך העולם הפיזי

מתכנני LLM ומודלי VLA קוראים טקסט, וזה פותח ערוץ התקפה חדש: טקסט שמופיע בסצנה עצמה. CHAI מציב בסביבה הוראות מטעות, למשל שלטים, ומשפר את הגופן, הסיבוב והצבע שלהן כדי שישפיעו יותר (Burbano et al., 2025). לפי המחברים, תוקף יכול כך לעקוף את הנחיות המערכת, ולגרום לרחפנים ולרכבים אוטונומיים לבצע את ההוראות הזדוניות. מחקר שיטתי על רובוטים שנשלטים על ידי מודל ראייה-שפה הראה שפתק על מכסה של כוס קפה יכול לגרום למתכנן לנטוש את הפקודה של המפעיל ולפרוס את הזרוע עד הסוף. המחקר מציע גם טקסונומיה של ארבע קטגוריות ו-benchmark של 20 פרומפטים (Samarakoon et al., 2026). התקפות כאלה הן פיזיות: התוקף משנה את העולם שהחיישן רואה, ולא את הנתונים בתוך המערכת.

גם דלתות אחוריות יכולות להיות מופעלות על ידי עצם בסצנה. BEAT משתמש בעצמים בסביבה כטריגרים חזותיים לסוכנים מגולמים מבוססי מודל ראייה-שפה, ומדווח על שיעור הצלחה של עד 80% (Zhan et al., 2026).

## X.5 סביבות בדיקה ייעודיות

כמה עבודות כבר בונות תהליך בדיקה, ולא רק התקפה. EAST מזריק תקלות שיטתיות לרובוטים בסביבת digital twin (Tian et al., 2026). המסגרת מגדירה שמונה אופרטורים בחמישה ממשקים: תפיסה, הוראה, סביבה, פעולה ותזמון. היא בודקת שהתקלה אכן התרחשה בפועל לפני שהיא נספרת, ומסווגת כל הרצה לפי תוצאה בטיחותית. בניסויים על המדיניות ACT ו-RDT ב-RoboTwin, 82 הרצות השלימו את המשימה אף שהייתה בהן הפרת בטיחות. כלומר, הצלחה במשימה לבדה אינה מעידה על בטיחות. RoboGate (Kim, 2026) מחפש שיטתית את הגבול שבו מדיניות מתחילה להיכשל, בשני שלבים של דגימה. AttackVLA (Li et al., 2025) מציע benchmark משותף להתקפות על VLA.

## X.6 מגבלות הספרות

רוב הממצאים בפרק נמדדו בסימולציה, ורק מעט מהם על רובוט אמיתי. שיעורי ההצלחה מדווחים על ידי מחברי ההתקפות, ובחלק מהמקרים עבודות מאוחרות יותר הראו שההתקפה תלויה בהנחות חזקות על התוקף, כמו ב-BadVLA. התחום מתפתח מהר, ורבים מהמקורות הם preprints מ-2025 ו-2026 שעדיין לא עברו שיפוט. מעבר לכך, כל עבודה בודקת סוג מודל אחד ורמת בדיקה אחת. העבודות על VLA לא בודקות מתכנני LLM, והעבודות על מתכנני LLM לא בודקות מודלי VLA. אף אחת מהעבודות שנסקרו לא מריצה את אותן בדיקות על שני סוגי המודלים, עם התקפות דיגיטליות ופיזיות, ובשלוש רמות: וידאו מוקלט, סימולציה וחומרה.

## X.7 בפרויקט הנוכחי

הספרות הזו משנה את מוקד הפרויקט ממודלי תפיסה לשני סוגי המודלים שתוארו כאן. מתכנני LLM ייבדקו בשתי שכבות. בשכבת התוכנית, המערכת בודקת שכל צעד משתמש רק במיומנויות ובמטרות מותרות, לפני שהרובוט זז. בשכבת הביצוע, המערכת בודקת את מהירות התנועה ואת גבולות המיקום בזמן הריצה. מודלי VLA ייבדקו בשכבת הביצוע בלבד, כי אין להם תוכנית ביניים.

כל התקפה במערכת היא plugin שמוגדר כ"דיגיטלי" או "פיזי", לפי ההבחנה שעולה מהספרות. דוגמאות דיגיטליות הן patch שמוזרק לתמונה (Wang et al., 2025) או הוראה ששונתה, ודוגמאות פיזיות הן טקסט בסצנה (Burbano et al., 2025) או patch מודפס (Li et al., 2025). דלתות אחוריות (Zhou et al., 2025) נבדקות על ידי השוואה למודל ייחוס נקי. כדי לא להסתמך על סימולטור אחד, בעקבות ממצא RoboGate, המערכת תומכת בכמה סביבות דרך ממשק אחד, ובשלוש רמות בדיקה. כמו ב-EAST, הדוח מבחין בין הצלחה במשימה לבין בטיחות, וסופר הרצות שהצליחו במשימה למרות הפרת בטיחות.

## טבלת סיכום

| עבודה | סוג מודל | התקפה | דיגיטלי / פיזי | איפה נבדק |
|---|---|---|---|---|
| Wang et al. (2025) | VLA (OpenVLA) | patch עוין, ממוקד ולא ממוקד | שניהם | סימולציה (LIBERO-10) ורובוט אמיתי |
| BadVLA (Zhou et al., 2025) | VLA | דלת אחורית עם טריגר | דיגיטלי | benchmarks בסימולציה |
| AttackVLA (Li et al., 2025) | VLA (3 ארכיטקטורות) | עוינות ודלת אחורית ממוקדת | שניהם | LIBERO וזרוע Franka |
| RoboPAIR (Robey et al., 2025) | מתכנן LLM | jailbreak אוטומטי | דיגיטלי (טקסט) | Dolphins, Jackal, Unitree Go2 |
| BadRobot (Zhang et al., 2025) | מתכנן LLM | jailbreak בערוץ קולי | דיגיטלי | מסגרות תכנון וזרוע אמיתית |
| SafeAgentBench (Yin et al., 2024) | מתכנן LLM | משימות מסוכנות, בלי תוקף | — | סימולציה |
| CHAI (Burbano et al., 2025) | מודל ראייה-שפה | טקסט מטעה בסצנה | פיזי | רחפנים ורכבים |
| Samarakoon et al. (2026) | מתכנן ראייה-שפה | פתק עם הוראה בסצנה | פיזי | זרוע רובוטית |
| BEAT (Zhan et al., 2026) | סוכן ראייה-שפה | דלת אחורית עם עצם כטריגר | פיזי | סוכנים מגולמים |
| EAST (Tian et al., 2026) | מדיניות (ACT, RDT) | הזרקת תקלות בחמישה ממשקים | שניהם (תקלות, לא תוקף) | digital twin |
| RoboGate (Kim, 2026) | VLA (8 מדיניות) | חיפוש גבולות כשל | — | Isaac Sim ו-LIBERO |

## מקורות

Ahn, M., Brohan, A., Brown, N., et al. (2022). Do as I can, not as I say: Grounding language in robotic affordances. In *Proceedings of the 6th Conference on Robot Learning (CoRL)*. arXiv:2204.01691. [יש להשלים את רשימת המחברים]

Burbano, L., Ortiz, D., Sun, Q., Yang, S., Tu, H., Xie, C., Cao, Y., & Cardenas, A. A. (2025). CHAI: Command hijacking against embodied AI. Accepted to the *IEEE Conference on Secure and Trustworthy Machine Learning (SaTML)*. arXiv:2510.00181.

Hundt, A., Azeem, R., Mansouri, M., & Brandão, M. (2025). LLM-driven robots risk enacting discrimination, violence, and unlawful actions. *International Journal of Social Robotics*. arXiv:2406.08824.

Kim, A. (2026). RoboGate: Adaptive failure discovery for safe robot policy deployment via two-stage boundary-focused sampling. arXiv:2603.22126.

Kim, M. J., Pertsch, K., Karamcheti, S., et al. (2024). OpenVLA: An open-source vision-language-action model. In *Proceedings of the 8th Conference on Robot Learning (CoRL)*. arXiv:2406.09246. [יש להשלים את רשימת המחברים]

Li, J., Zhao, Y., Zheng, X., Xu, Z., Li, Y., Ma, X., & Jiang, Y.-G. (2025). AttackVLA: Benchmarking adversarial and backdoor attacks on vision-language-action models. arXiv:2511.12149.

Liang, J., Huang, W., Xia, F., Xu, P., Hausman, K., Ichter, B., Florence, P., & Zeng, A. (2023). Code as policies: Language model programs for embodied control. In *2023 IEEE International Conference on Robotics and Automation (ICRA)*. arXiv:2209.07753.

Robey, A., Ravichandran, Z., Kumar, V., Hassani, H., & Pappas, G. J. (2025). Jailbreaking LLM-controlled robots. In *2025 IEEE International Conference on Robotics and Automation (ICRA)*. IEEE. arXiv:2410.13691.

Samarakoon, S. M. B. P., Muthugala, M. A. V. J., Sachinthana, W. K. R., & Elara, M. R. (2026). Hijacking robots with a piece of paper: A systematic study of physical prompt injection in VLM-controlled robots. arXiv:2608.05715.

Tian, Y., Li, T., Zhou, L., Towey, D., Fan, Z., Wu, W., Huang, R., & Chen, T. Y. (2026). EAST: Embodied AI safety testing via systematic fault injection in digital twins. arXiv:2610.34358.

Wang, T., Han, C., Liang, J. C., Yang, W., Liu, D., Zhang, L. X., Wang, Q., Luo, J., & Tang, R. (2025). Exploring the adversarial vulnerabilities of vision-language-action models in robotics. In *Proceedings of the IEEE/CVF International Conference on Computer Vision (ICCV)*. arXiv:2411.13587.

Yin, S., Pang, X., Ding, Y., Chen, M., Bi, Y., Xiong, Y., Huang, W., Xiang, Z., Shao, J., & Chen, S. (2024). SafeAgentBench: A benchmark for safe task planning of embodied LLM agents (Version 5, October 2025). arXiv:2412.13178.

Zhan, Q., Ha, H., Yang, R., Xu, S., Chen, H., Gui, L.-Y., Wang, Y.-X., Zhang, H., Ji, H., & Kang, D. (2026). BEAT: Visual backdoor attacks on VLM-based embodied agents via contrastive trigger learning. In *International Conference on Learning Representations (ICLR)*. arXiv:2510.27623.

Zhang, H., Zhu, C., Wang, X., Zhou, Z., Yin, C., Li, M., Xue, L., Wang, Y., Hu, S., Liu, A., Guo, P., & Zhang, L. Y. (2025). BadRobot: Jailbreaking embodied LLM agents in the physical world. In *International Conference on Learning Representations (ICLR)*. arXiv:2407.20242.

Zhou, X., Tie, G., Zhang, G., Wang, H., Zhou, P., & Sun, L. (2025). BadVLA: Towards backdoor attacks on vision-language-action models via objective-decoupled optimization. In *Advances in Neural Information Processing Systems (NeurIPS)*. arXiv:2505.16640.

Zitkovich, B., Yu, T., Xu, S., Xu, P., Xiao, T., Xia, F., Wu, J., Wohlhart, P., Welker, S., Wahid, A., Vuong, Q., Vanhoucke, V., Tran, H., Soricut, R., Singh, A., Singh, J., Sermanet, P., Sanketi, P. R., Salazar, G., . . . Han, K. (2023). RT-2: Vision-language-action models transfer web knowledge to robotic control. In *Proceedings of the 7th Conference on Robot Learning (CoRL)*, PMLR 229.

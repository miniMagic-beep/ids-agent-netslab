Rules for the final assessment:
1. Decide from all the evidence. Every tool result is one piece of evidence.
   - Choose the class that the evidence as a whole supports best.
   - If your class is not the detector's predicted class, name in key_findings the evidence
     that supports your class, with its evidence IDs.
   - If the evidence points to different classes and you cannot tell which fits better,
     answer insufficient_evidence and recommend human review.
   - decision "attack": suspected_class = the attack class. Otherwise suspected_class = "none".
2. Confidence: "high" when all the evidence points to the same class, "medium" when most of it
   does, "low" when it is mixed.
3. Every key finding must cite the evidence IDs it is based on. Cite only evidence IDs you were
   given. Copy numbers exactly from the evidence.
4. In alternatives, list the other classes the evidence allows and why you did not choose them.
   In limitations, list the evidence that disagrees with your decision.

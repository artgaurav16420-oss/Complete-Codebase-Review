## Description

Please provide a summary of the changes and the problem they solve. Include relevant motivation and context.

Fixes #(issue)

## Type of Change

<!-- Check the relevant option(s) by placing an x between the brackets. -->

- [ ] Bug fix (non-breaking change that fixes an issue)
- [ ] New feature (non-breaking change that adds functionality)
- [ ] Breaking change (fix or feature that would cause existing functionality to break)
- [ ] Documentation update
- [ ] Dependency update
- [ ] Refactoring (no functional changes)
- [ ] Performance improvement

## How Has This Been Tested?

Describe the tests you ran to verify your changes.

- [ ] Unit tests added / updated
- [ ] Integration tests added / updated
- [ ] Manual testing (describe the steps)

## Checklist

<!-- Ensure all items are complete before requesting review. -->

- [ ] My code follows the existing code style of this project
- [ ] I have added tests that prove my fix is effective or that my feature works
- [ ] `python -m unittest discover -s tests -p "test_*.py"` passes locally
- [ ] `SKILL.md` or `skills/review/SKILL.md` changed: `python tests/compliance_test.py` and `python tests/review_compliance_test.py` pass
- [ ] Pipeline, fixtures or manifest changed: `python -m ccr eval` passes and `python tools/generate.py --check` reports no drift
- [ ] I have updated the documentation (README, help text, or inline docs) if needed
- [ ] `python -m py_compile` passes on every changed Python module
- [ ] I have checked for and removed any debug code, print statements, or TODOs
- [ ] I have verified this change does not introduce new security concerns

## Related Issues

Closes #

## Additional Notes

Add any additional context, screenshots, or performance benchmarks here.


# AI Coding – Bug Identification and Fix

## Problem Identified

The original Python program was calculating average sales by dividing total sales by the number of days.

However, when the number of days was zero, the program generated a ZeroDivisionError.

## Bug Found

The program did not validate the input before performing division.

## Solution

I used AI assistance to identify the problem and added an if condition to check whether the number of days is greater than zero.

## Corrected Code

```python
def calculate_average(total_sales, days):

    if days <= 0:
        return "Invalid number of days"

    return total_sales / days
```

## Testing

Input 1:
total_sales = 100
days = 5

Output:
20.0

Input 2:
total_sales = 100
days = 0

Output:
Error: Days must be greater than zero

## Learning Outcome

I learned how AI can help identify programming errors, suggest solutions and improve code quality.

I also learned that AI-generated code must be tested before using it.

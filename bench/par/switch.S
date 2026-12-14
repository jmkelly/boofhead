// rdi = pointer to the slot that saves the old stack pointer
// rsi = the stack pointer to resume
.globl boofhead_switch
.type boofhead_switch,@function
boofhead_switch:
  pushq %rbp
  pushq %rbx
  pushq %r12
  pushq %r13
  pushq %r14
  pushq %r15
  movq %rsp, (%rdi)
  movq %rsi, %rsp
  popq %r15
  popq %r14
  popq %r13
  popq %r12
  popq %rbx
  popq %rbp
  ret
.size boofhead_switch,.-boofhead_switch
